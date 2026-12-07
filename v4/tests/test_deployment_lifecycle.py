"""GPU deployment lifecycle: DELETE terminates real GPUs honestly (requested/pending)."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client():
    from v4.api.main import app
    return TestClient(app)


def _user(client, org):
    email = f"{uuid.uuid4().hex[:8]}@ex.com"
    client.post("/auth/register", json={"name": "X", "email": email, "password": "StrongPass123!", "organization": org})
    tok = client.post("/auth/login", json={"email": email, "password": "StrongPass123!"}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    org_id = client.get("/api/v1/auth/me", headers=h).json()["organization_id"]
    return h, org_id


def _seed(dep_id, org_id, *, is_real, deploy_job_id=None):
    from v4.inference.vllm_adapter import DeploymentRecord, _DEPLOYMENTS
    _DEPLOYMENTS[dep_id] = DeploymentRecord(
        deployment_id=dep_id, model_id="m", hf_id="h", engine="vllm", quantisation="",
        gpu_model="H100", gpu_count=1, provider="runpod", region="us",
        status="provisioning" if is_real else "mock", organization_id=org_id,
        is_real=is_real, deploy_job_id=deploy_job_id,
    )


def test_real_delete_requests_gpu_termination(client, monkeypatch):
    h, org = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org, is_real=True, deploy_job_id="job-123")

    import v4.execution.durable_pipeline as dp
    calls = {}
    def _cancel(job_id, user_id=None, organization_id=None, **k):
        calls["args"] = (job_id, organization_id)
        return {"job_id": job_id, "status": "cancelled"}
    monkeypatch.setattr(dp, "cancel_durable_job", _cancel)

    r = client.delete(f"/api/v1/deployments/{dep}", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["termination"] == "requested"
    assert calls["args"] == ("job-123", org)

    from v4.inference.vllm_adapter import _DEPLOYMENTS
    assert _DEPLOYMENTS[dep].status == "stopped"


def test_real_delete_pending_when_cancel_fails(client, monkeypatch):
    h, org = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org, is_real=True, deploy_job_id="job-xyz")

    import v4.execution.durable_pipeline as dp
    monkeypatch.setattr(dp, "cancel_durable_job",
                        lambda *a, **k: {"error": "transition_failed", "status": "running"})

    r = client.delete(f"/api/v1/deployments/{dep}", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["termination"] == "pending"

    from v4.inference.vllm_adapter import _DEPLOYMENTS
    assert _DEPLOYMENTS[dep].status == "stopping"  # not falsely "stopped"


def test_mock_delete_marks_stopped_without_provider_call(client, monkeypatch):
    h, org = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org, is_real=False)

    import v4.execution.durable_pipeline as dp
    def _boom(*a, **k):
        raise AssertionError("mock deployment must not call cancel_durable_job")
    monkeypatch.setattr(dp, "cancel_durable_job", _boom)

    r = client.delete(f"/api/v1/deployments/{dep}", headers=h)
    assert r.status_code == 200
    assert r.json()["termination"] == "not_applicable"