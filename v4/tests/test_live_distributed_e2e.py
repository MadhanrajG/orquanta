"""OrQuanta 2.0 — Live Distributed Execution & Recovery E2E Tests.

Executes against REAL PostgreSQL 16, REAL Redis 7, and a SEPARATELY RUNNING
Celery Worker consuming queues ``orquanta.jobs,orquanta.ops``:
  Authenticated FastAPI -> RBAC -> SafetyGovernor -> PostgreSQL -> Redis
  -> External Celery Worker -> LocalGPUProvider CPU / Safe Mock -> PG Result + Audit

Skips cleanly on developer hosts without live PostgreSQL + Redis + Celery Worker.
When ORQUANTA_REQUIRE_INTEGRATION=1 (GitHub Actions staging jobs), any missing
backing service or worker causes an immediate test failure (never skipped).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from v4.tests.test_helpers import integration_required, redact_url

PG_TEST_URL = os.getenv(
    "POSTGRES_TEST_URL",
    os.getenv("DATABASE_URL", "postgresql+psycopg2://orquanta:orquanta-dev-change-me@localhost:5432/orquanta_test"),
)
REDIS_TEST_URL = os.getenv("REDIS_TEST_URL", os.getenv("REDIS_URL", "redis://localhost:6379/0"))


def _libpq(url: str) -> str:
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://", "postgresql+psycopg://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix):]
    return url


def _probe_live_stack() -> tuple[bool, bool, bool, str]:
    pg_ok = False
    redis_ok = False
    worker_ok = False
    reasons: list[str] = []

    try:
        import psycopg2
        conn = psycopg2.connect(_libpq(PG_TEST_URL), connect_timeout=2)
        conn.close()
        pg_ok = True
    except Exception as exc:
        reasons.append(f"pg={exc}")

    try:
        import redis as redis_lib
        client = redis_lib.from_url(REDIS_TEST_URL, socket_connect_timeout=2)
        client.ping()
        client.close()
        redis_ok = True
    except Exception as exc:
        reasons.append(f"redis={exc}")

    if redis_ok:
        try:
            from v4.execution.celery_app import celery_app
            pong = celery_app.control.inspect(timeout=2.0).ping() or {}
            worker_ok = len(pong) > 0
            if not worker_ok:
                reasons.append("celery=no_live_workers")
        except Exception as exc:
            reasons.append(f"celery={exc}")

    return pg_ok, redis_ok, worker_ok, "; ".join(reasons)


PG_UP, REDIS_UP, WORKER_UP, _PROBE_ERR = _probe_live_stack()
LIVE_STACK_UP = PG_UP and REDIS_UP and WORKER_UP

pytestmark = pytest.mark.skipif(
    not LIVE_STACK_UP and not integration_required(),
    reason=f"Live PG+Redis+Celery Worker stack unavailable ({redact_url(PG_TEST_URL)}): {_PROBE_ERR}",
)


@pytest.fixture
def live_distributed_env(monkeypatch):
    """Point FastAPI + auth + job_db + reconciler cleanly at live PostgreSQL + Redis."""
    assert PG_UP, f"PostgreSQL unreachable ({redact_url(PG_TEST_URL)}): {_PROBE_ERR}"
    assert REDIS_UP, f"Redis unreachable ({redact_url(REDIS_TEST_URL)}): {_PROBE_ERR}"
    assert WORKER_UP, f"No live Celery worker responded on inspect.ping(): {_PROBE_ERR}"

    import psycopg2
    import psycopg2.extras
    from v4.agents.safety_governor import get_governor
    from v4.api import main as main_mod
    from v4.api.middleware import auth as auth_mod
    from v4.database import persistence as persistence_mod
    from v4.execution import job_db, reconciler

    pg_libpq = _libpq(PG_TEST_URL)

    # Restore PostgreSQL + Redis connections (overriding conftest SQLite test_database fixture)
    monkeypatch.setenv("DATABASE_URL", PG_TEST_URL)
    monkeypatch.setenv("REDIS_URL", REDIS_TEST_URL)
    monkeypatch.setenv("CELERY_ENABLED", "true")
    monkeypatch.setenv("REQUIRE_DURABLE_QUEUE", "true")
    monkeypatch.setenv("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK", "true")
    monkeypatch.setenv("REQUIRE_HIGH_COST_APPROVAL", "true")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("ORQUANTA_ENV", "development")

    monkeypatch.setattr(job_db, "DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(job_db, "USE_PG", True)
    monkeypatch.setattr(job_db, "PH", "%s")
    monkeypatch.setattr(reconciler, "USE_PG", True)
    monkeypatch.setattr(reconciler, "PH", "%s")
    monkeypatch.setattr(persistence_mod, "_DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(persistence_mod, "_USE_PG", True)

    monkeypatch.setattr(auth_mod, "_DATABASE_URL", PG_TEST_URL)
    monkeypatch.setattr(auth_mod, "_USE_PG", True)
    monkeypatch.setattr(auth_mod, "_redis_blacklist_client", None)
    monkeypatch.setattr(auth_mod, "_redis_blacklist_failed_at", None)

    main_g = main_mod.get_current_user.__globals__
    monkeypatch.setitem(main_g, "_DATABASE_URL", PG_TEST_URL)
    monkeypatch.setitem(main_g, "_USE_PG", True)
    monkeypatch.setitem(main_g, "_redis_blacklist_client", None)
    monkeypatch.setitem(main_g, "_redis_blacklist_failed_at", None)
    monkeypatch.setitem(main_g, "JWT_SECRET", auth_mod.JWT_SECRET)

    gov = get_governor()
    monkeypatch.setattr(gov, "_emergency_stop", False)
    monkeypatch.setattr(gov, "_stop_reason", "")
    monkeypatch.setattr(gov, "auto_approve_limit", 100.0)

    org_a = str(uuid.uuid4())
    org_b = str(uuid.uuid4())
    uid_a = str(uuid.uuid4())
    uid_b = str(uuid.uuid4())
    uid_adm = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    conn = psycopg2.connect(pg_libpq, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur = conn.cursor()
        for oid, name in [(org_a, "Live Org A"), (org_b, "Live Org B")]:
            cur.execute(
                """INSERT INTO organizations
                   (id, name, slug, plan, daily_budget_usd, monthly_quota_usd, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, 'pro', 5000.0, 50000.0, TRUE, %s, %s)""",
                (oid, name, f"live-{oid[:8]}", now, now),
            )
        for uid, oid, role in [
            (uid_a, org_a, "user"),
            (uid_b, org_b, "user"),
            (uid_adm, org_a, "admin"),
        ]:
            cur.execute(
                """INSERT INTO users
                   (id, organization_id, email, hashed_password, name, role, is_active, created_at, updated_at)
                   VALUES (%s, %s, %s, 'live-test', %s, %s, TRUE, %s, %s)""",
                (uid, oid, f"{uid[:8]}@live.orquanta.local", f"user-{uid[:8]}", role, now, now),
            )
        conn.commit()
    finally:
        conn.close()

    tok_a = auth_mod.create_access_token(uid_a, f"{uid_a[:8]}@live.orquanta.local", role="user", org_id=org_a)
    tok_b = auth_mod.create_access_token(uid_b, f"{uid_b[:8]}@live.orquanta.local", role="user", org_id=org_b)
    tok_adm = auth_mod.create_access_token(uid_adm, f"{uid_adm[:8]}@live.orquanta.local", role="admin", org_id=org_a)

    created_job_ids: list[str] = []
    created_webhook_ids: list[str] = []
    created_schedule_ids: list[str] = []
    created_wizard_ids: list[str] = []
    client = TestClient(main_mod.app)

    try:
        yield {
            "client": client,
            "pg_libpq": pg_libpq,
            "org_a": org_a,
            "org_b": org_b,
            "uid_a": uid_a,
            "uid_b": uid_b,
            "uid_adm": uid_adm,
            "headers_a": {"Authorization": f"Bearer {tok_a}"},
            "headers_b": {"Authorization": f"Bearer {tok_b}"},
            "headers_adm": {"Authorization": f"Bearer {tok_adm}"},
            "track_job": created_job_ids.append,
            "track_webhook": created_webhook_ids.append,
            "track_schedule": created_schedule_ids.append,
            "track_wizard": created_wizard_ids.append,
        }
    finally:
        c2 = psycopg2.connect(pg_libpq)
        try:
            cur2 = c2.cursor()
            for wid in created_webhook_ids:
                cur2.execute("DELETE FROM webhook_deliveries WHERE webhook_id = %s", (wid,))
                cur2.execute("DELETE FROM webhooks WHERE id = %s", (wid,))
            for sid in created_schedule_ids:
                cur2.execute("DELETE FROM schedule_runs WHERE schedule_id = %s", (sid,))
                cur2.execute("DELETE FROM schedules WHERE id = %s", (sid,))
            for wz in created_wizard_ids:
                cur2.execute("DELETE FROM wizard_sessions WHERE session_id = %s", (wz,))
            cur2.execute("DELETE FROM billing_subscriptions WHERE org_id IN (%s, %s)", (org_a, org_b))
            cur2.execute("DELETE FROM stripe_webhook_events WHERE org_id IN (%s, %s)", (org_a, org_b))
            cur2.execute("DELETE FROM free_notebooks WHERE goal = 'PG 010 notebook probe'")
            for jid in created_job_ids:
                cur2.execute("DELETE FROM outbox_events WHERE aggregate_id = %s", (jid,))
                cur2.execute("DELETE FROM audit_log WHERE job_id = %s", (jid,))
                cur2.execute("DELETE FROM job_events WHERE job_id = %s", (jid,))
                cur2.execute("DELETE FROM jobs WHERE id = %s", (jid,))
            cur2.execute("DELETE FROM users WHERE organization_id IN (%s, %s)", (org_a, org_b))
            cur2.execute("DELETE FROM organizations WHERE id IN (%s, %s)", (org_a, org_b))
            c2.commit()
        finally:
            c2.close()


def _poll_job_terminal(client: TestClient, job_id: str, headers: dict[str, str], timeout_s: float = 40.0) -> dict:
    deadline = time.time() + timeout_s
    last: dict = {}
    while time.time() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}/status", headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last.get("status") in ("completed", "failed", "cancelled"):
            return last
        time.sleep(0.5)
    raise AssertionError(f"Timed out waiting for job {job_id}; last state={last}")


def test_live_api_postgres_redis_celery_worker_cpu_e2e(live_distributed_env):
    """Real API -> RBAC -> SafetyGovernor -> PostgreSQL -> Redis -> External Worker -> CPU Execution."""
    import psycopg2
    import psycopg2.extras
    from v4.execution.tasks import execute_gpu_job

    client: TestClient = live_distributed_env["client"]
    idem_key = f"live-idem-{uuid.uuid4().hex}"
    corr_id = f"live-corr-{uuid.uuid4().hex[:10]}"

    resp = client.post(
        "/api/v1/jobs/durable",
        headers={
            **live_distributed_env["headers_a"],
            "X-Idempotency-Key": idem_key,
            "X-Request-ID": corr_id,
        },
        json={
            "intent": "Live CI CPU workload verification",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('LIVE_DISTRIBUTED_CPU_OK')",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5,
        },
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()
    job_id = created["id"]
    live_distributed_env["track_job"](job_id)
    assert created["dispatch_via"].startswith("celery:")

    # Wait for SEPARATELY RUNNING Celery worker to execute and persist completion in PostgreSQL
    final = _poll_job_terminal(client, job_id, live_distributed_env["headers_a"])
    assert final["status"] == "completed", final
    assert final["exit_code"] == 0
    assert final["provider"] == "local"
    assert float(final.get("cost_incurred_usd") or 0.0) == 0.0
    print(f"[LiveE2E] job_id={job_id} task={created['dispatch_via']} status={final['status']} exit={final['exit_code']}")

    # Events + correlation ID + worker output persisted via PG
    ev_resp = client.get(f"/api/v1/jobs/{job_id}/events", headers=live_distributed_env["headers_a"])
    assert ev_resp.status_code == 200
    events = ev_resp.json()["events"]
    event_types = {e["event_type"] for e in events}
    assert {"job_created", "provisioning_started", "job_completed"}.issubset(event_types)
    assert any(corr_id in json.dumps(e.get("payload") or {}) for e in events)
    assert any("LIVE_DISTRIBUTED_CPU_OK" in (e.get("message") or "") for e in events)

    # PG audit_log persisted API submit + worker completion
    conn = psycopg2.connect(live_distributed_env["pg_libpq"], cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur = conn.cursor()
        cur.execute("SELECT action, agent_name, outcome FROM audit_log WHERE job_id = %s", (job_id,))
        audits = cur.fetchall()
    finally:
        conn.close()
    assert {"job.submit", "execute_gpu_job_completed"}.issubset({a["action"] for a in audits})

    # Idempotent replay returns exact same job without re-dispatching
    replay = client.post(
        "/api/v1/jobs/durable",
        headers={
            **live_distributed_env["headers_a"],
            "X-Idempotency-Key": idem_key,
            "X-Request-ID": corr_id,
        },
        json={
            "intent": "Live CI CPU workload verification",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "provider": "local",
            "script": "print('LIVE_DISTRIBUTED_CPU_OK')",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5,
        },
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == job_id

    # Redelivering duplicate Celery task for finished job is idempotently skipped by real worker
    dup_res = execute_gpu_job.apply_async(
        kwargs={
            "job_id": job_id,
            "intent": "Duplicate delivery check",
            "gpu_type": "CPU",
            "gpu_count": 1,
            "script": "print('SHOULD_NOT_RUN')",
            "provider_preference": "local",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5.0,
            "tags": {"correlation_id": corr_id},
        },
        queue="orquanta.jobs",
    ).get(timeout=20)
    assert dup_res["status"] == "skipped"
    assert dup_res["reason"] == "already_completed"

    # Cross-tenant RBAC isolation against PG
    assert client.get(f"/api/v1/jobs/{job_id}/status", headers=live_distributed_env["headers_b"]).status_code == 403
    assert client.get(f"/api/v1/jobs/{job_id}/events", headers=live_distributed_env["headers_b"]).status_code == 403


def test_live_approval_release_and_cancellation(live_distributed_env):
    """High-cost gate -> pending_approval -> RBAC 403 -> Admin approve -> External Worker; plus Cancel."""
    client: TestClient = live_distributed_env["client"]

    # Safe CI mock mode (USE_REAL_PROVIDERS='false' for cloud provider 'runpod' -> $0 real spend)
    resp = client.post(
        "/api/v1/jobs/durable",
        headers=live_distributed_env["headers_a"],
        json={
            "intent": "Live approval release check",
            "gpu_type": "H100",
            "gpu_count": 2,
            "provider": "runpod",
            "max_cost_usd": 250.0,
            "max_runtime_minutes": 60,
        },
    )
    assert resp.status_code == 201, resp.text
    hi_job = resp.json()
    job_id = hi_job["id"]
    live_distributed_env["track_job"](job_id)
    assert hi_job["status"] == "pending_approval"

    # Non-admin user rejected
    assert client.post(f"/api/v1/jobs/{job_id}/approve", headers=live_distributed_env["headers_a"]).status_code == 403

    # Admin approves -> dispatched to live Celery worker
    app_resp = client.post(f"/api/v1/jobs/{job_id}/approve", headers=live_distributed_env["headers_adm"])
    assert app_resp.status_code == 200, app_resp.text
    assert app_resp.json()["dispatch_via"].startswith("celery:")

    done = _poll_job_terminal(client, job_id, live_distributed_env["headers_a"], timeout_s=45.0)
    assert done["status"] == "completed", done

    # Cancel a second pending_approval job
    c_resp = client.post(
        "/api/v1/jobs/durable",
        headers=live_distributed_env["headers_a"],
        json={
            "intent": "Live cancel check",
            "gpu_type": "H100",
            "gpu_count": 2,
            "provider": "runpod",
            "max_cost_usd": 300.0,
        },
    )
    cancel_id = c_resp.json()["id"]
    live_distributed_env["track_job"](cancel_id)
    del_resp = client.delete(f"/api/v1/jobs/{cancel_id}", headers=live_distributed_env["headers_a"])
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "cancelled"


def test_live_outbox_recovery_and_stuck_job_reconciler(live_distributed_env):
    """Outbox flush + stuck-job lease reconciliation executed by live orquanta.ops Celery worker."""
    import psycopg2
    import psycopg2.extras
    from v4.execution import job_db
    from v4.execution.reconciler import flush_outbox, reconcile_stuck_jobs

    # 1. Outbox recovery: persist job + unpublished outbox row, trigger ops worker flush_outbox
    job = job_db.create_job(
        intent="Live outbox recovery CPU check",
        gpu_type="CPU",
        gpu_count=1,
        user_id=live_distributed_env["uid_a"],
        organization_id=live_distributed_env["org_a"],
        script="print('LIVE_OUTBOX_RECOVERY_OK')",
        provider="local",
        max_cost_usd=0.0,
        idempotency_key=f"outbox-{uuid.uuid4().hex}",
        metadata={"correlation_id": "live-outbox-corr"},
    )
    live_distributed_env["track_job"](job["id"])
    job_db.insert_outbox_event(
        aggregate_type="job",
        aggregate_id=job["id"],
        event_type="submit_job",
        payload={
            "job_id": job["id"],
            "intent": job["intent"],
            "gpu_type": "CPU",
            "gpu_count": 1,
            "script": "print('LIVE_OUTBOX_RECOVERY_OK')",
            "provider_preference": "local",
            "max_cost_usd": 0.0,
            "max_runtime_minutes": 5.0,
            "tags": {"correlation_id": "live-outbox-corr"},
        },
    )

    flush_res = flush_outbox.apply_async(queue="orquanta.ops").get(timeout=20)
    assert flush_res["dispatched"] >= 1
    assert flush_res["errors"] == 0

    done = _poll_job_terminal(
        live_distributed_env["client"],
        job["id"],
        live_distributed_env["headers_a"],
    )
    assert done["status"] == "completed", done

    # 2. Stuck-job reconciliation with non-zero lease_generation on real PG + ops worker
    stuck = job_db.create_job(
        intent="Live stuck job reconciliation check",
        gpu_type="H100",
        gpu_count=1,
        user_id=live_distributed_env["uid_a"],
        organization_id=live_distributed_env["org_a"],
        provider="runpod",
        idempotency_key=f"stuck-{uuid.uuid4().hex}",
    )
    live_distributed_env["track_job"](stuck["id"])
    stale_time = datetime.now(timezone.utc) - timedelta(minutes=60)
    conn = psycopg2.connect(live_distributed_env["pg_libpq"], cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        cur = conn.cursor()
        cur.execute(
            """UPDATE jobs
               SET status = 'running',
                   provider_job_id = 'mock-stuck-live-1',
                   celery_task_id = 'dead-worker-1',
                   lease_generation = 2,
                   last_heartbeat = %s,
                   worker_lease_expiry = %s
               WHERE id = %s""",
            (stale_time, stale_time, stuck["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    rec_res = reconcile_stuck_jobs.apply_async(queue="orquanta.ops").get(timeout=20)
    assert rec_res["checked"] >= 1
    assert rec_res["failed"] >= 1

    reconciled = job_db.get_job(stuck["id"], organization_id=live_distributed_env["org_a"])
    assert reconciled is not None
    assert reconciled["status"] == "failed"


def test_live_postgres_migrations_008_and_009_persistence(live_distributed_env):
    """Verify migrations 008 & 009 tables (webhooks, schedules, wizard_sessions) on live PostgreSQL 16."""
    from v4.database import persistence

    client: TestClient = live_distributed_env["client"]
    # Webhook PG roundtrip
    wh_resp = client.post(
        "/api/v1/webhooks",
        headers=live_distributed_env["headers_a"],
        json={"url": "https://93.184.215.14/live-pg", "events": ["job_completed"]},
    )
    assert wh_resp.status_code == 201, wh_resp.text
    wid = wh_resp.json()["id"]
    live_distributed_env["track_webhook"](wid)
    assert persistence.get_webhook_record(wid)["id"] == wid

    # Schedule PG roundtrip
    sc_resp = client.post(
        "/api/v1/schedules",
        headers=live_distributed_env["headers_a"],
        json={"goal": "PG 008 schedule probe", "cron_expr": "*/15 * * * *", "budget_usd": 10.0},
    )
    assert sc_resp.status_code == 201, sc_resp.text
    sid = sc_resp.json()["id"]
    live_distributed_env["track_schedule"](sid)
    assert persistence.get_schedule_record(sid)["id"] == sid

    # Wizard session PG roundtrip
    wz_resp = client.post("/api/v1/wizard/sessions", headers=live_distributed_env["headers_a"])
    assert wz_resp.status_code == 201, wz_resp.text
    wz_id = wz_resp.json()["session_id"]
    live_distributed_env["track_wizard"](wz_id)
    assert persistence.get_wizard_session_record(wz_id)["session_id"] == wz_id

    # Migration 010: Billing subscription, Stripe webhook idempotency & Free notebook PG roundtrip
    sub_org = live_distributed_env["org_a"]
    persistence.upsert_billing_subscription(
        {
            "org_id": sub_org,
            "stripe_customer_id": f"cus_live_{sub_org[:8]}",
            "stripe_subscription_id": f"sub_live_{sub_org[:8]}",
            "plan": "pro",
            "status": "active",
            "current_period_end": "2099-01-01T00:00:00+00:00",
        }
    )
    assert persistence.get_billing_subscription_record(sub_org)["plan"] == "pro"
    evt_id = f"evt_live_{sub_org[:8]}"
    assert persistence.record_stripe_webhook_event_if_new(evt_id, "checkout.session.completed", sub_org) is True
    assert persistence.record_stripe_webhook_event_if_new(evt_id, "checkout.session.completed", sub_org) is False

    nb_resp = client.post("/api/v1/free/notebook", json={"goal": "PG 010 notebook probe"})
    assert nb_resp.status_code == 200, nb_resp.text
    nb_id = nb_resp.json()["job_id"]
    assert persistence.get_free_notebook_record(nb_id)["job_id"] == nb_id
