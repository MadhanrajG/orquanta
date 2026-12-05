"""OrQuanta 2.0 — Staging Durable Job Flow & Infrastructure Hardening Tests.

Validates the full durable execution lifecycle end-to-end against real Alembic
migrated schema, FastAPI HTTP/RBAC/JWT layer, PolicyEnforcer & SafetyGovernor
gates, Celery task state machine, LocalGPUProvider & mocked ProviderRouter,
outage handling (fail-closed HTTP 503 vs transactional outbox + flush_outbox),
audit trail persistence, and PostgreSQL SQL shape/parameter bindings.

External cloud providers and real PostgreSQL/Redis daemons are NOT invoked here;
real PostgreSQL/Redis integration lives in test_postgresql_integration.py and
test_redis_celery_integration.py.
"""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from v4.execution import durable_pipeline, job_db, reconciler, tasks
from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture
def staging_env(test_database, monkeypatch):
    """Configure real Alembic SQLite DB + two tenant users + one admin user."""
    monkeypatch.setattr(job_db, "_DB_FILE", test_database)
    monkeypatch.setattr(job_db, "USE_PG", False)
    monkeypatch.setattr(job_db, "PH", "?")
    monkeypatch.setattr(reconciler, "USE_PG", False)
    monkeypatch.setattr(reconciler, "PH", "?")

    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("ORQUANTA_ENV", "development")
    monkeypatch.setenv("USE_REAL_PROVIDERS", "true")
    monkeypatch.setenv("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK", "true")
    monkeypatch.setenv("REQUIRE_HIGH_COST_APPROVAL", "true")
    monkeypatch.setenv("REQUIRE_DURABLE_QUEUE", "false")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("CELERY_ENABLED", "true")

    # Ensure SafetyGovernor is unstopped and clean
    from v4.agents.safety_governor import get_governor
    gov = get_governor()
    monkeypatch.setattr(gov, "_emergency_stop", False)
    monkeypatch.setattr(gov, "_stop_reason", "")
    monkeypatch.setattr(gov, "auto_approve_limit", 100.0)

    # Seed two tenants + users + admin into test_database
    now = datetime.now(timezone.utc).isoformat()
    uid_a = f"usr-stg-a-{uuid.uuid4().hex[:8]}"
    uid_b = f"usr-stg-b-{uuid.uuid4().hex[:8]}"
    uid_adm = f"usr-stg-adm-{uuid.uuid4().hex[:8]}"
    org_a = f"org-stg-a-{uuid.uuid4().hex[:8]}"
    org_b = f"org-stg-b-{uuid.uuid4().hex[:8]}"

    conn = sqlite3.connect(test_database)
    try:
        for oid, name in [(org_a, "Staging Org A"), (org_b, "Staging Org B")]:
            conn.execute(
                """INSERT OR IGNORE INTO organizations
                   (id, name, slug, plan, daily_budget_usd, monthly_quota_usd, is_active, created_at, updated_at)
                   VALUES (?, ?, ?, 'pro', 5000.0, 50000.0, 1, ?, ?)""",
                (oid, name, oid.lower(), now, now),
            )
        for uid, oid, email, role in [
            (uid_a, org_a, f"{uid_a}@example.com", "user"),
            (uid_b, org_b, f"{uid_b}@example.com", "user"),
            (uid_adm, org_a, f"{uid_adm}@example.com", "admin"),
        ]:
            conn.execute(
                """INSERT OR IGNORE INTO users
                   (id, organization_id, email, hashed_password, name, role, is_active, created_at, updated_at)
                   VALUES (?, ?, ?, 'hashed-test', ?, ?, 1, ?, ?)""",
                (uid, oid, email, uid, role, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    import v4.api.main as main_mod
    from v4.api.middleware.auth import create_access_token

    token_a = create_access_token(uid_a, f"{uid_a}@example.com", role="user", org_id=org_a)
    token_b = create_access_token(uid_b, f"{uid_b}@example.com", role="user", org_id=org_b)
    token_adm = create_access_token(uid_adm, f"{uid_adm}@example.com", role="admin", org_id=org_a)

    # Ensure auth secret seen by main_mod matches what signed the tokens
    import v4.api.middleware.auth as auth_mod
    main_mod.get_current_user.__globals__["JWT_SECRET"] = auth_mod.JWT_SECRET

    client = TestClient(main_mod.app)
    return {
        "client": client,
        "db_path": test_database,
        "org_a": org_a,
        "org_b": org_b,
        "uid_a": uid_a,
        "uid_b": uid_b,
        "uid_adm": uid_adm,
        "headers_a": {"Authorization": f"Bearer {token_a}"},
        "headers_b": {"Authorization": f"Bearer {token_b}"},
        "headers_adm": {"Authorization": f"Bearer {token_adm}"},
    }


def test_durable_e2e_api_to_worker_local_audit_and_idempotency(staging_env, monkeypatch):
    """Full API -> Auth/RBAC -> Policy -> DB -> Celery worker -> LocalProvider -> DB -> Audit."""
    dispatched: list[dict] = []

    def _sync_apply_async(*, kwargs=None, queue=None, **opts):
        task_id = f"celery-{uuid.uuid4().hex[:8]}"
        dispatched.append({"kwargs": kwargs, "queue": queue, "task_id": task_id})
        tasks.execute_gpu_job.push_request(id=task_id, retries=0)
        try:
            res = tasks.execute_gpu_job.run(**kwargs)
        finally:
            tasks.execute_gpu_job.pop_request()
        m = MagicMock()
        m.id = task_id
        m.result = res
        return m

    monkeypatch.setattr(tasks.execute_gpu_job, "apply_async", _sync_apply_async)

    client: TestClient = staging_env["client"]
    idem_key = f"idem-{uuid.uuid4().hex}"
    corr_id = f"corr-{uuid.uuid4().hex[:10]}"

    resp = client.post(
        "/api/v1/jobs/durable",
        headers={
            **staging_env["headers_a"],
            "X-Idempotency-Key": idem_key,
            "X-Request-ID": corr_id,
        },
        json={
            "intent": "Verify CPU matrix step cleanly",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('STAGING_E2E_OK')",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    job_id = body["id"]
    assert body["dispatch_via"].startswith("celery:")
    assert len(dispatched) == 1
    assert dispatched[0]["queue"] == "orquanta.jobs"

    # Durable status endpoint verifies worker persisted completion
    st_resp = client.get(f"/api/v1/jobs/{job_id}/status", headers=staging_env["headers_a"])
    assert st_resp.status_code == 200, st_resp.text
    st = st_resp.json()
    assert st["status"] == "completed"
    assert st["exit_code"] == 0
    assert st["provider"] == "local"
    assert float(st["cost_incurred_usd"] or 0.0) == 0.0

    # Events include correlation_id & completion
    ev_resp = client.get(f"/api/v1/jobs/{job_id}/events", headers=staging_env["headers_a"])
    assert ev_resp.status_code == 200
    ev_data = ev_resp.json()
    assert ev_data["event_count"] >= 4
    assert any(
        corr_id in json.dumps(ev.get("payload") or {})
        for ev in ev_data["events"]
    )

    # Audit log persisted both submit and worker completion
    conn = sqlite3.connect(staging_env["db_path"])
    conn.row_factory = sqlite3.Row
    try:
        audits = [
            dict(r)
            for r in conn.execute(
                "SELECT action, agent_name, outcome, payload FROM audit_log WHERE job_id = ?",
                (job_id,),
            ).fetchall()
        ]
    finally:
        conn.close()
    actions = {a["action"] for a in audits}
    assert "job.submit" in actions
    assert "execute_gpu_job_completed" in actions

    # Idempotent replay with same X-Idempotency-Key returns same job & does NOT re-dispatch
    replay_resp = client.post(
        "/api/v1/jobs/durable",
        headers={
            **staging_env["headers_a"],
            "X-Idempotency-Key": idem_key,
            "X-Request-ID": corr_id,
        },
        json={
            "intent": "Verify CPU matrix step cleanly",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('STAGING_E2E_OK')",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5,
        },
    )
    assert replay_resp.status_code == 201
    assert replay_resp.json()["id"] == job_id
    assert len(dispatched) == 1  # Zero duplicate Celery dispatches

    # Cross-tenant isolation strictly denies Org B
    assert client.get(f"/api/v1/jobs/{job_id}/status", headers=staging_env["headers_b"]).status_code == 403
    assert client.get(f"/api/v1/jobs/{job_id}/events", headers=staging_env["headers_b"]).status_code == 403
    assert client.delete(f"/api/v1/jobs/{job_id}", headers=staging_env["headers_b"]).status_code == 403


def test_durable_approval_gate_rbac_and_admin_unblock(staging_env, monkeypatch):
    """High-cost durable jobs pause at pending_approval until admin approves."""
    dispatched: list[dict] = []

    def _mock_apply(*, kwargs=None, queue=None, **opts):
        dispatched.append({"kwargs": kwargs, "queue": queue})
        m = MagicMock()
        m.id = f"celery-{uuid.uuid4().hex[:8]}"
        return m

    monkeypatch.setattr(tasks.execute_gpu_job, "apply_async", _mock_apply)
    client: TestClient = staging_env["client"]

    # Budget $250 exceeds SafetyGovernor.auto_approve_limit ($100)
    resp = client.post(
        "/api/v1/jobs/durable",
        headers=staging_env["headers_a"],
        json={
            "intent": "Train large multi-GPU transformer",
            "gpu_type": "H100",
            "gpu_count": 2,
            "provider": "runpod",
            "max_cost_usd": 250.0,
            "max_runtime_minutes": 60,
        },
    )
    assert resp.status_code == 201, resp.text
    job = resp.json()
    job_id = job["id"]
    assert job["status"] == "pending_approval"
    assert job["dispatch_via"] == "pending_approval"
    assert len(dispatched) == 0

    # Non-admin user cannot approve
    deny_resp = client.post(f"/api/v1/jobs/{job_id}/approve", headers=staging_env["headers_a"])
    assert deny_resp.status_code == 403
    assert len(dispatched) == 0

    # Admin approves -> transitions pending_approval -> queued & dispatches to Celery
    ok_resp = client.post(f"/api/v1/jobs/{job_id}/approve", headers=staging_env["headers_adm"])
    assert ok_resp.status_code == 200, ok_resp.text
    ok_body = ok_resp.json()
    assert ok_body["status"] == "queued"
    assert ok_body["dispatch_via"].startswith("celery:")
    assert len(dispatched) == 1

    # Hard PolicyDenied (budget > $5000 tenant daily cap) -> HTTP 403
    denied_resp = client.post(
        "/api/v1/jobs/durable",
        headers=staging_env["headers_a"],
        json={
            "intent": "Exceed tenant spend cap",
            "gpu_type": "H100",
            "gpu_count": 8,
            "provider": "runpod",
            "max_cost_usd": 99999.0,
            "max_runtime_minutes": 120,
        },
    )
    assert denied_resp.status_code == 403


def test_real_mode_provider_router_five_tuple_and_cancel(staging_env, monkeypatch):
    """Real provider path unpacks 5-tuple cleanly, terminates pod, and supports cancellation."""
    monkeypatch.setenv("USE_REAL_PROVIDERS", "true")

    fake_instance = MagicMock()
    fake_instance.instance_id = "pod-mock-contract-1"
    fake_instance.provider = "runpod"
    fake_instance.hourly_cost_usd = 2.49
    fake_instance.region = "US-TX-3"

    fake_router = MagicMock()

    async def _spin_up(**kwargs):
        return fake_instance, {"provider": "runpod"}

    terminated: list[str] = []

    async def _terminate(inst_id):
        terminated.append(inst_id)
        return True

    fake_provider = MagicMock()
    fake_provider.terminate = _terminate
    fake_router.spin_up_cheapest = _spin_up
    fake_router._providers = {"runpod": fake_provider}

    from v4.execution.pipeline import JobPipeline, get_pipeline

    async def _fake_run_container(self, fake_job, log_cb, max_runtime_minutes):
        log_cb(fake_job.job_id, "stdout", "Epoch 1 completed")
        # Return exact 5-tuple contract: (code, stdout, stderr, peak_util, peak_mem)
        return (0, "Epoch 1 completed\n", "", 91.5, 42.0)

    monkeypatch.setattr("v4.providers.provider_router.get_router", lambda: fake_router)
    monkeypatch.setattr(JobPipeline, "_run_container_job", _fake_run_container)

    # Create job directly in queued state and run Celery task synchronously
    job = job_db.create_job(
        intent="Cloud 5-tuple contract verification",
        gpu_type="A100",
        gpu_count=1,
        user_id=staging_env["uid_a"],
        organization_id=staging_env["org_a"],
        provider="runpod",
        max_cost_usd=20.0,
        idempotency_key=f"cloud-{uuid.uuid4().hex}",
    )
    task_id = f"celery-{uuid.uuid4().hex[:8]}"
    tasks.execute_gpu_job.push_request(id=task_id, retries=0)
    try:
        res = tasks.execute_gpu_job.run(
            job_id=job["id"],
            intent=job["intent"],
            gpu_type="A100",
            gpu_count=1,
            script="echo ok",
            provider_preference="runpod",
            max_cost_usd=20.0,
            max_runtime_minutes=10.0,
            tags={"correlation_id": "corr-real-5tuple"},
        )
    finally:
        tasks.execute_gpu_job.pop_request()

    assert res["status"] == "completed"
    assert res["exit_code"] == 0
    assert terminated == ["pod-mock-contract-1"]

    persisted = job_db.get_job(job["id"], organization_id=staging_env["org_a"])
    assert persisted is not None
    assert persisted["status"] == "completed"
    assert persisted["gpu_peak_util_pct"] == pytest.approx(91.5)
    assert persisted["gpu_peak_mem_gb"] == pytest.approx(42.0)
    assert persisted["gpu_type"] == "A100"

    # Cancellation of a pending_approval durable job via DELETE endpoint
    monkeypatch.setattr(tasks.execute_gpu_job, "apply_async", lambda **kw: MagicMock(id="unused"))
    client: TestClient = staging_env["client"]
    hi_resp = client.post(
        "/api/v1/jobs/durable",
        headers=staging_env["headers_a"],
        json={
            "intent": "Job to cancel cleanly",
            "gpu_type": "H100",
            "gpu_count": 2,
            "provider": "runpod",
            "max_cost_usd": 300.0,
        },
    )
    cancel_id = hi_resp.json()["id"]
    del_resp = client.delete(f"/api/v1/jobs/{cancel_id}", headers=staging_env["headers_a"])
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "cancelled"
    assert job_db.get_job(cancel_id, organization_id=staging_env["org_a"])["status"] == "cancelled"


def test_transient_retry_requeue_and_audit(staging_env, monkeypatch):
    """Pre-provision _TransientError cleanly transitions provisioning -> queued and increments retry."""
    fake_router = MagicMock()

    async def _no_capacity(**kwargs):
        from v4.providers.base_provider import InsufficientCapacityError
        raise InsufficientCapacityError("No H100 available")

    fake_router.spin_up_cheapest = _no_capacity
    monkeypatch.setattr("v4.providers.provider_router.get_router", lambda: fake_router)

    job = job_db.create_job(
        intent="Retry backoff test",
        gpu_type="H100",
        gpu_count=1,
        user_id=staging_env["uid_a"],
        organization_id=staging_env["org_a"],
        provider="runpod",
        idempotency_key=f"retry-{uuid.uuid4().hex}",
    )

    class _RetryCalled(Exception):
        pass

    retry_calls: list[dict] = []

    def _fake_retry(*, exc=None, countdown=None, max_retries=None):
        retry_calls.append({"exc": exc, "countdown": countdown, "max_retries": max_retries})
        raise _RetryCalled(str(exc))

    monkeypatch.setattr(tasks.execute_gpu_job, "retry", _fake_retry)
    task_id = f"celery-{uuid.uuid4().hex[:8]}"
    tasks.execute_gpu_job.push_request(id=task_id, retries=0)
    try:
        with pytest.raises(_RetryCalled):
            tasks.execute_gpu_job.run(
                job_id=job["id"],
                intent=job["intent"],
                gpu_type="H100",
                gpu_count=1,
                provider_preference="runpod",
                tags={"correlation_id": "corr-retry"},
            )
    finally:
        tasks.execute_gpu_job.pop_request()

    assert len(retry_calls) == 1
    assert retry_calls[0]["max_retries"] == 3
    updated = job_db.get_job(job["id"], organization_id=staging_env["org_a"])
    assert updated["status"] == "queued"
    assert int(updated["retry_count"]) == 1


def test_broker_outage_fail_closed_vs_outbox_recovery(staging_env, monkeypatch):
    """REQUIRE_DURABLE_QUEUE=true fails closed with HTTP 503; false writes outbox & flush_outbox recovers."""
    client: TestClient = staging_env["client"]

    def _broken_broker(*, kwargs=None, queue=None, **opts):
        raise ConnectionError("Redis connection refused")

    monkeypatch.setattr(tasks.execute_gpu_job, "apply_async", _broken_broker)

    # 1. Fail-closed mode -> HTTP 503
    monkeypatch.setenv("REQUIRE_DURABLE_QUEUE", "true")
    resp_503 = client.post(
        "/api/v1/jobs/durable",
        headers=staging_env["headers_a"],
        json={
            "intent": "Must reject when queue down",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "max_cost_usd": 0.0,
        },
    )
    assert resp_503.status_code == 503

    # 2. Resilient outbox mode -> HTTP 201 queued to outbox_events, then flush_outbox dispatches
    monkeypatch.setenv("REQUIRE_DURABLE_QUEUE", "false")
    resp_outbox = client.post(
        "/api/v1/jobs/durable",
        headers=staging_env["headers_a"],
        json={
            "intent": "Queue via outbox when Redis blips",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('OUTBOX_RECOVERED')",
            "max_cost_usd": 0.0,
        },
    )
    assert resp_outbox.status_code == 201, resp_outbox.text
    out_job = resp_outbox.json()
    assert out_job["dispatch_via"] == "outbox"

    # Broker recovers -> flush_outbox dispatches task & marks outbox row published
    recovered: list[dict] = []

    def _recovered_apply(*, kwargs=None, queue=None, task_id=None, **opts):
        recovered.append(kwargs)
        m = MagicMock()
        m.id = f"celery-rec-{uuid.uuid4().hex[:6]}"
        return m

    monkeypatch.setattr(tasks.execute_gpu_job, "apply_async", _recovered_apply)
    flush_res = reconciler.flush_outbox.run()
    assert flush_res["dispatched"] >= 1
    assert flush_res["errors"] == 0
    assert any(r["job_id"] == out_job["id"] for r in recovered)


def test_postgres_sql_parameter_bindings_and_staging_preflight(monkeypatch):
    """Verify PG INSERT statements match column/value/parameter counts & preflight exits cleanly."""
    recorded: list[tuple[str, tuple]] = []

    class _FakeCursor:
        def execute(self, sql, params=()):
            recorded.append((sql, params))

        def fetchone(self):
            sql, _ = recorded[-1]
            if sql.strip().upper().startswith("SELECT * FROM JOBS"):
                return None
            return {"id": "pg-job-1", "status": "queued"}

        def close(self):
            pass

    class _FakeConn:
        def cursor(self):
            return _FakeCursor()

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(job_db, "USE_PG", True)
    monkeypatch.setattr(job_db, "PH", "%s")
    monkeypatch.setattr(job_db, "_get_conn", lambda: _FakeConn())

    job = job_db.create_job(
        intent="PG param parity check",
        gpu_type="H100",
        gpu_count=1,
        user_id="usr-pg",
        organization_id="org-pg",
        idempotency_key="plain-string-not-jsonb",
        metadata={"correlation_id": "corr-pg"},
    )
    assert job["id"] == "pg-job-1"

    insert_job_sql, insert_job_params = next(
        (s, p) for s, p in recorded if "INSERT INTO jobs" in s
    )
    cols_block = insert_job_sql.split("(", 1)[1].split(")", 1)[0]
    vals_block = insert_job_sql.split("VALUES (", 1)[1].rsplit(")", 1)[0]
    cols = [c.strip() for c in cols_block.split(",")]
    vals = [v.strip() for v in vals_block.split(",")]
    assert len(cols) == 19
    assert len(vals) == 19
    assert len(insert_job_params) == 15
    # Verify jsonb cast binds JSON metadata (index -2), while idempotency_key (index -3) is plain text
    assert insert_job_params[-3] == "plain-string-not-jsonb"
    assert json.loads(insert_job_params[-2])["correlation_id"] == "corr-pg"

    audit_id = job_db.write_audit_entry(
        organization_id="org-pg",
        job_id="pg-job-1",
        agent_name="api",
        action="job.submit",
        payload={"k": "v"},
    )
    assert audit_id is not None
    audit_sql, audit_params = next(
        (s, p) for s, p in recorded if "INSERT INTO audit_log" in s
    )
    assert len(audit_params) == 13
    assert "%s::jsonb" in audit_sql

    # Preflight script reports BLOCKED (exit 2) when PG/Redis URLs are unavailable
    from v4.scripts.verify_staging_infra import main as verify_main

    exit_code = verify_main(["--postgres-url", "", "--redis-url", "", "--check-only"])
    assert exit_code == 2
