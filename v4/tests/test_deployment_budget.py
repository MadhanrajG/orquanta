"""Per-tenant budget enforcement BEFORE provisioning (projection-based)."""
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


def _deploy_body():
    return {
        "model_id": "meta-llama/Llama-3.1-8B-Instruct",
        "engine": "vllm",
        "quantisation": "fp16",
        "gpu_model": "H100",
        "gpu_count": 1,
        "provider": "runpod",
        "region": "us-east-1",
    }


def test_deploy_blocked_when_projected_exceeds_cap(client, monkeypatch):
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "1.00")  # tiny cap
    h, org = _user(client, "Org A")
    r = client.post("/api/v1/deployments", json=_deploy_body(), headers=h)
    assert r.status_code == 402
    detail = r.json()["detail"]
    assert detail["error"] == "budget_exceeded"
    assert detail["daily_cap_usd"] == 1.00


def test_deploy_allowed_within_cap_returns_budget(client, monkeypatch):
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "100000")
    h, org = _user(client, "Org A")
    r = client.post("/api/v1/deployments", json=_deploy_body(), headers=h)
    assert r.status_code == 201
    body = r.json()
    assert body["budget"]["daily_cap_usd"] == 100000.0
    assert body["budget"]["basis"] == "incurred_plus_projected_committed_burn"
    assert body["budget"]["remaining_usd"] >= 0


def test_cap_is_per_tenant(client, monkeypatch):
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "50.00")  # below one H100/day (60)
    h1, _ = _user(client, "Org A")
    h2, _ = _user(client, "Org B")
    # Org A is blocked
    assert client.post("/api/v1/deployments", json=_deploy_body(), headers=h1).status_code == 402
    # Org B with same cap is also evaluated independently (still blocked at 60>50) —
    # the point is A's state does not leak into B's evaluation.
    assert client.post("/api/v1/deployments", json=_deploy_body(), headers=h2).status_code == 402


def test_gate_disabled_when_cap_zero(client, monkeypatch):
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "0")
    h, org = _user(client, "Org A")
    r = client.post("/api/v1/deployments", json=_deploy_body(), headers=h)
    assert r.status_code == 201
    assert "budget" not in r.json()  # enforcement disabled => no budget block


def test_existing_active_deployments_count_toward_projection(client, monkeypatch):
    # First deployment allowed under a generous cap.
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "200.00")
    h, org = _user(client, "Org A")

    # Seed an ACTIVE REAL deployment burning 2.50/hr => 60/day projected.
    from v4.inference.vllm_adapter import DeploymentRecord, _DEPLOYMENTS
    seed_id = f"dep-{uuid.uuid4().hex[:8]}"
    _DEPLOYMENTS[seed_id] = DeploymentRecord(
        deployment_id=seed_id, model_id="m", hf_id="h", engine="vllm", quantisation="",
        gpu_model="H100", gpu_count=1, provider="runpod", region="us",
        status="ready", organization_id=org, is_real=True, hourly_rate_usd=2.50,
    )
    # Now lower the cap so existing(60) + new(60) = 120 > 100 => blocked.
    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "100.00")
    r = client.post("/api/v1/deployments", json=_deploy_body(), headers=h)
    assert r.status_code == 402
    assert r.json()["detail"]["projected_daily_cost_usd"] == 120.0


def test_incurred_cost_counts_toward_cap(monkeypatch):
    """Actual incurred spend today + candidate burn must respect the cap."""
    from v4.inference.budget import BudgetExceeded, enforce_org_budget

    monkeypatch.setenv("ORQUANTA_ORG_DAILY_BUDGET_USD", "100.00")
    # No active deployments; candidate burns 2.50/hr => 60/day committed.
    # Already incurred 50 today => 50 + 60 = 110 > 100 => blocked.
    with pytest.raises(BudgetExceeded) as ei:
        enforce_org_budget("orgA", [], extra_hourly_usd=2.50, incurred_usd=50.0)
    assert ei.value.projected_usd == 110.0

    # Within cap: incurred 10 + 60 = 70 <= 100 => allowed, summary splits it.
    summary = enforce_org_budget("orgA", [], extra_hourly_usd=2.50, incurred_usd=10.0)
    assert summary["incurred_today_usd"] == 10.0
    assert summary["committed_24h_usd"] == 60.0
    assert summary["projected_daily_cost_usd"] == 70.0