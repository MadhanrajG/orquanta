"""Benchmark router: real store, readiness + tenant scoping, honest mock labelling."""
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


def _seed(dep_id, org_id, *, status, is_real, endpoint=None):
    from v4.inference.vllm_adapter import DeploymentRecord, _DEPLOYMENTS
    _DEPLOYMENTS[dep_id] = DeploymentRecord(
        deployment_id=dep_id, model_id="m", hf_id="h", engine="vllm", quantisation="",
        gpu_model="H100", gpu_count=1, provider="runpod", region="us",
        status=status, organization_id=org_id, is_real=is_real,
        inference_endpoint=endpoint,
    )


def _body(dep_id):
    return {"model_id": "meta-llama/Llama-3.1-8B-Instruct", "deployment_id": dep_id,
            "num_requests": 4, "concurrency": 2, "prompt_tokens": 32}


def test_ready_mock_deployment_runs_synthetic(client):
    h, org = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org, status="ready", is_real=False, endpoint="http://mock.local:8000/v1")
    r = client.post("/api/v1/benchmarks", json=_body(dep), headers=h)
    assert r.status_code == 202
    body = r.json()
    assert body["is_measured"] is False
    assert "SYNTHETIC MOCK" in body["note"]


def test_not_ready_deployment_conflicts(client):
    h, org = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org, status="provisioning", is_real=True, endpoint=None)
    r = client.post("/api/v1/benchmarks", json=_body(dep), headers=h)
    assert r.status_code == 409
    assert "not ready" in r.json()["detail"]


def test_other_org_deployment_is_404(client):
    h, _ = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, "org-B", status="ready", is_real=False, endpoint="http://x/v1")
    r = client.post("/api/v1/benchmarks", json=_body(dep), headers=h)
    assert r.status_code == 404


def test_unknown_deployment_falls_back_to_mock(client):
    h, _ = _user(client, "Org A")
    r = client.post("/api/v1/benchmarks", json=_body("does-not-exist"), headers=h)
    assert r.status_code == 202
    assert "SYNTHETIC MOCK" in r.json()["note"]