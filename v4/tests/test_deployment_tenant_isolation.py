"""Security: model deployments must be tenant-isolated (no cross-org reads/deletes)."""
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


def _seed(deployment_id, org_id):
    from v4.inference.vllm_adapter import DeploymentRecord, _DEPLOYMENTS
    _DEPLOYMENTS[deployment_id] = DeploymentRecord(
        deployment_id=deployment_id, model_id="m", hf_id="h", engine="vllm",
        quantisation="", gpu_model="H100", gpu_count=1, provider="mock", region="us",
        status="mock", organization_id=org_id,
    )


def test_list_is_scoped_to_own_org(client):
    ha, org_a = _user(client, "Org A")
    hb, _ = _user(client, "Org B")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org_a)

    a_list = client.get("/api/v1/deployments", headers=ha).json()
    b_list = client.get("/api/v1/deployments", headers=hb).json()

    assert dep in [d["deployment_id"] for d in a_list["deployments"]]
    assert dep not in [d["deployment_id"] for d in b_list["deployments"]]


def test_get_cross_tenant_is_404(client):
    ha, org_a = _user(client, "Org A")
    hb, _ = _user(client, "Org B")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org_a)

    assert client.get(f"/api/v1/deployments/{dep}", headers=ha).status_code == 200
    assert client.get(f"/api/v1/deployments/{dep}", headers=hb).status_code == 404


def test_delete_cross_tenant_is_404_and_does_not_stop(client):
    ha, org_a = _user(client, "Org A")
    hb, _ = _user(client, "Org B")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org_a)

    r = client.delete(f"/api/v1/deployments/{dep}", headers=hb)
    assert r.status_code == 404

    # Owner still sees it as not-stopped (B's delete had no effect).
    from v4.inference.vllm_adapter import _DEPLOYMENTS
    assert _DEPLOYMENTS[dep].status == "mock"


def test_owner_can_delete(client):
    ha, org_a = _user(client, "Org A")
    dep = f"dep-{uuid.uuid4().hex[:8]}"
    _seed(dep, org_a)
    r = client.delete(f"/api/v1/deployments/{dep}", headers=ha)
    assert r.status_code == 200