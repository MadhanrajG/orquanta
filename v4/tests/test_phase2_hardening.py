"""OrQuanta 2.0 — Phase 2 Hardening, Lifecycle & Metering Regression Tests."""
from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.fernet import Fernet


from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture
def two_org_clients():
    from fastapi.testclient import TestClient
    from v4.api.main import app
    from v4.api.middleware.auth import register_user, create_access_token

    import uuid
    uid = uuid.uuid4().hex[:8]
    u_a = register_user(f"p2a_{uid}@org-a.test", "StrongPass#123", f"OrgA-{uid}")
    u_b = register_user(f"p2b_{uid}@org-b.test", "StrongPass#123", f"OrgB-{uid}")
    tok_a = create_access_token(u_a["id"], u_a["email"], u_a.get("role", "member"), org_id=u_a["organization_id"])
    tok_b = create_access_token(u_b["id"], u_b["email"], u_b.get("role", "member"), org_id=u_b["organization_id"])
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}
    with TestClient(app) as tc:
        yield tc, h_a, h_b, u_a, u_b


def test_require_production_config_rejects_local_fallback_demo_and_disabled_queue():
    from v4.startup_validator import require_production_config

    good = {
        "DATABASE_URL": "postgresql://u:p@db.internal:5432/orquanta",
        "REDIS_URL": "redis://r:6379/0",
        "JWT_SECRET_KEY": "k" * 48,
        "ORQUANTA_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "CORS_ORIGINS": "https://orquanta.com",
    }
    assert require_production_config(good) == []

    bad_cpu = require_production_config({**good, "ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK": "true"})
    assert any("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK" in p for p in bad_cpu)

    bad_q = require_production_config({**good, "REQUIRE_DURABLE_QUEUE": "false"})
    assert any("REQUIRE_DURABLE_QUEUE" in p for p in bad_q)

    bad_demo = require_production_config({**good, "DEMO_MODE": "true"})
    assert any("DEMO_MODE" in p for p in bad_demo)


@pytest.mark.asyncio
async def test_reconciler_unwraps_runpod_dict_status_and_generic_providers():
    from v4.execution.reconciler import _async_get_instance_status
    from v4.inference.deployment_reconciler import _instance_status

    mock_runpod_running = SimpleNamespace(
        get_pod_status=AsyncMock(return_value={"id": "pod-1", "desiredStatus": "RUNNING"})
    )
    assert await _async_get_instance_status(mock_runpod_running, "pod-1") == "running"
    assert await _instance_status(mock_runpod_running, "pod-1") == "running"

    mock_runpod_term = SimpleNamespace(
        get_pod_status=AsyncMock(return_value={"id": "pod-1", "desiredStatus": "TERMINATED"})
    )
    assert await _async_get_instance_status(mock_runpod_term, "pod-1") == "terminated"
    assert await _instance_status(mock_runpod_term, "pod-1") == "terminated"

    mock_generic = SimpleNamespace(get_instance_status=AsyncMock(return_value="running"))
    assert await _async_get_instance_status(mock_generic, "inst-aws-1") == "running"
    assert await _instance_status(mock_generic, "inst-aws-1") == "running"


@pytest.mark.asyncio
async def test_base_provider_verify_terminated_polls_until_gone():
    from v4.providers.base_provider import BaseGPUProvider

    class DummyProvider(BaseGPUProvider):
        PROVIDER_NAME = "dummy"
        def __init__(self):
            super().__init__()
            self.calls = 0
        async def list_instances(self, region=None):
            return []
        async def spin_up(self, gpu_type, gpu_count=1, region=None, spot=True, tags=None):
            raise NotImplementedError
        async def terminate(self, instance_id, region=None):
            return True
        async def get_metrics(self, instance_id, region=None):
            return []
        async def get_spot_prices(self, gpu_type, regions=None):
            return []
        async def is_available(self):
            return True
        async def get_instance_status(self, instance_id, region=None):
            self.calls += 1
            return "running" if self.calls == 1 else "terminated"

    prov = DummyProvider()
    res = await prov.verify_terminated("inst-1", attempts=3, interval_s=0.01)
    assert res["verified"] is True
    assert res["status"] == "terminated"
    assert res["attempts"] == 2


def test_tasks_cleanup_partial_provision_on_lease_lost():
    from v4.execution import tasks

    fake_job = {
        "id": "job-leak-1",
        "organization_id": "org-a",
        "user_id": "u-1",
        "status": "queued",
        "lease_generation": 0,
        "provider_job_id": None,
        "provider": "runpod",
    }
    terminated = []

    with (
        patch.object(tasks, "get_job_raw", return_value=fake_job),
        patch.object(tasks, "update_job_status", return_value=True),
        patch.object(tasks, "update_job_heartbeat", return_value=True),
        patch.object(tasks, "append_job_event"),
        patch.object(tasks, "_is_mock_mode", return_value=False),
        patch.object(tasks, "_real_provision", return_value=("pod-orphan-9", "runpod", 2.49, "US-TX-3")),
        patch.object(tasks, "claim_job_lease", return_value=None),
        patch.object(tasks, "_safe_terminate", side_effect=lambda iid, prov: terminated.append((iid, prov)) or {"terminated": True, "verified": True}),
    ):
        out = tasks.execute_gpu_job.run(
            job_id="job-leak-1",
            intent="train",
            gpu_type="H100",
            gpu_count=1,
        )
        assert out["status"] == "skipped"
        assert out["reason"] == "lease_lost"
        assert terminated == [("pod-orphan-9", "runpod")]


def test_cancel_durable_job_reports_verified_termination():
    from v4.execution import durable_pipeline

    fake_job = {
        "id": "job-cancel-1",
        "organization_id": "org-a",
        "user_id": "u-1",
        "status": "running",
        "lease_generation": 1,
        "worker_id": "w-1",
        "provider_job_id": "pod-cancel-9",
        "provider": "runpod",
        "metadata": "{}",
    }
    with (
        patch.object(durable_pipeline, "get_job", return_value=fake_job),
        patch.object(durable_pipeline, "update_job_status", return_value=True),
        patch.object(durable_pipeline, "append_job_event"),
        patch.object(durable_pipeline, "write_audit_entry"),
        patch("v4.execution.tasks._safe_terminate", return_value={"terminated": True, "verified": True, "status": "terminated", "simulated": False}),
    ):
        res = durable_pipeline.cancel_durable_job(
            job_id="job-cancel-1",
            user_id="u-1",
            organization_id="org-a",
        )
        assert res["status"] == "cancelled"
        assert res["termination_verified"] is True
        assert res["termination"]["status"] == "terminated"


def test_idempotent_metering_ledger_and_tenant_reconciliation(two_org_clients):
    """Idempotent metering_ledger prevents duplicate charges and isolates tenants."""
    from v4.database.persistence import record_metering_event

    tc, h_a, h_b, u_a, u_b = two_org_clients
    org_a = u_a["organization_id"]
    org_b = u_b["organization_id"]

    first = record_metering_event(
        organization_id=org_a,
        user_id=u_a["id"],
        idempotency_key="job:idem-test-1:compute",
        resource_type="gpu_compute",
        resource_id="job-1",
        provider="runpod",
        quantity=1.5,
        unit="gpu_hours",
        provider_cost_usd=3.00,
        customer_cost_usd=3.75,
    )
    dup = record_metering_event(
        organization_id=org_a,
        user_id=u_a["id"],
        idempotency_key="job:idem-test-1:compute",
        resource_type="gpu_compute",
        resource_id="job-1",
        provider="runpod",
        quantity=1.5,
        unit="gpu_hours",
        provider_cost_usd=3.00,
        customer_cost_usd=3.75,
    )
    other_org = record_metering_event(
        organization_id=org_b,
        user_id=u_b["id"],
        idempotency_key="job:idem-test-1:compute",
        resource_type="gpu_compute",
        resource_id="job-1b",
        provider="runpod",
        quantity=0.5,
        unit="gpu_hours",
        provider_cost_usd=1.00,
        customer_cost_usd=1.25,
    )
    assert first is not None and first["deduplicated"] is False
    assert dup is not None and dup["deduplicated"] is True
    assert other_org is not None and other_org["deduplicated"] is False

    rec_a = tc.get("/api/v1/usage/reconciliation", headers=h_a)
    assert rec_a.status_code == 200
    body_a = rec_a.json()
    assert body_a["by_resource_type"]["gpu_compute"]["provider_cost_usd"] == pytest.approx(3.0, abs=1e-4)
    assert body_a["by_resource_type"]["gpu_compute"]["customer_cost_usd"] == pytest.approx(3.75, abs=1e-4)
    assert body_a["margin_usd"] == pytest.approx(0.75, abs=1e-4)

    # Cross-tenant reconciliation request rejected with 403
    cross = tc.get(f"/api/v1/usage/reconciliation?organization_id={org_b}", headers=h_a)
    assert cross.status_code == 403


def test_cross_tenant_wizard_and_goals_isolation(two_org_clients):
    tc, h_a, h_b, _u_a, _u_b = two_org_clients
    wz = tc.post("/api/v1/wizard/sessions", headers=h_a)
    assert wz.status_code == 201
    sid = wz.json()["session_id"]
    assert wz.json().get("organization_id")
    # User B (different org) cannot access session
    cross_wz = tc.get(f"/api/v1/wizard/sessions/{sid}", headers=h_b)
    assert cross_wz.status_code == 403

    # Goal submitted by A cannot be read by B
    g = tc.post("/api/v1/goals", json={"raw_text": "Benchmark Llama 3 8B on A100"}, headers=h_a)
    assert g.status_code == 202
    gid = g.json()["goal_id"]
    assert tc.get(f"/api/v1/goals/{gid}", headers=h_b).status_code == 404


def test_provider_health_includes_coreweave():
    from v4.execution.provider_health import PROVIDERS_TO_CHECK, _check_provider

    assert "coreweave" in PROVIDERS_TO_CHECK
    res = _check_provider("coreweave")
    assert res["provider"] == "coreweave"


def test_upsert_job_persists_organization_id(two_org_clients):
    from v4.database.persistence import upsert_job, load_all_jobs

    _tc, _ha, _hb, u_a, u_b = two_org_clients
    job_id = "job-org-persist-check"
    upsert_job({
        "job_id": job_id,
        "goal_id": "goal-persist",
        "user_id": u_a["id"],
        "organization_id": u_a["organization_id"],
        "status": "completed",
        "provider": "runpod",
        "gpu_type": "H100",
    })
    all_jobs = load_all_jobs()
    matching = [j for j in all_jobs if j.get("id") == job_id or j.get("job_id") == job_id]
    assert len(matching) == 1
    assert matching[0]["organization_id"] == u_a["organization_id"]
    assert matching[0]["organization_id"] != u_b["organization_id"]


def test_ergo_runtime_uses_dynamic_inference_flag(monkeypatch):
    from v4.agents import ergo_agent_runtime
    from v4.inference import gateway

    monkeypatch.setenv("USE_REAL_INFERENCE", "false")
    assert gateway._is_real_inference_enabled() is False
    monkeypatch.setenv("USE_REAL_INFERENCE", "true")
    assert gateway._is_real_inference_enabled() is True
    assert hasattr(ergo_agent_runtime, "ErgoAgentRuntime")


def test_usage_ledger_endpoint_filtering_and_isolation(two_org_clients):
    from v4.database.persistence import record_metering_event

    tc, h_a, h_b, u_a, u_b = two_org_clients
    record_metering_event(
        organization_id=u_a["organization_id"],
        user_id=u_a["id"],
        idempotency_key="inf:req-ledger-1:tokens",
        resource_type="inference_tokens",
        resource_id="req-ledger-1",
        provider="mock",
        quantity=250.0,
        unit="tokens",
        provider_cost_usd=0.001,
        customer_cost_usd=0.002,
    )
    res_a = tc.get("/api/v1/usage/ledger?resource_type=inference_tokens", headers=h_a)
    assert res_a.status_code == 200
    events_a = res_a.json()["events"]
    assert any(e["resource_id"] == "req-ledger-1" for e in events_a)

    res_b = tc.get("/api/v1/usage/ledger?resource_type=inference_tokens", headers=h_b)
    assert res_b.status_code == 200
    events_b = res_b.json()["events"]
    assert not any(e["resource_id"] == "req-ledger-1" for e in events_b)

    cross = tc.get(f"/api/v1/usage/ledger?organization_id={u_a['organization_id']}", headers=h_b)
    assert cross.status_code == 403
