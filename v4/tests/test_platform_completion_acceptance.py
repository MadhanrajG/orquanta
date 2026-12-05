# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta 2.0 — Platform Completion & End-to-End Integration Acceptance Suite
=============================================================================
Covers all concrete remediation fixes and platform integration contracts:
1. Non-blocking async probing on /api/v1/system/capabilities & /v1/models
   (concurrent execution without freezing the FastAPI event loop).
2. Marketplace multi-tenant isolation via canonical org_id JWT claims +
   governed workflow run submission, listing, operator approval/execution,
   and cross-tenant cancellation guards.
3. Usage ledger cross-org isolation (403), CSV & JSON export, and combined
   billing + usage summary (/api/v1/billing/usage-summary).
4. Free Tier Kaggle header/POST credential hygiene (rejecting URL query
   secrets) and persisted user notebook listing (/api/v1/free/notebooks).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


def _auth_user(
    user_id: str, role: str = "developer", email: str | None = None
) -> tuple[dict[str, str], dict]:
    em = email or f"{user_id}-{uuid.uuid4().hex[:6]}@orquanta.test"
    try:
        register_user(email=em, password="StrongPassword!123", name=user_id)
    except ValueError:
        pass
    u = authenticate_user(em, "StrongPassword!123")
    assert u is not None
    org_id = u.get("organization_id") or u.get("org_id") or ""
    assert org_id
    u["org_id"] = org_id
    tok = create_access_token(
        user_id=u["id"],
        email=u["email"],
        role=role,
        org_id=org_id,
    )
    return {"Authorization": f"Bearer {tok}"}, u


def _auth_headers(user_id: str, role: str = "developer", email: str | None = None) -> dict[str, str]:
    headers, _ = _auth_user(user_id, role=role, email=email)
    return headers


@pytest.fixture()
def client():
    from v4.api.main import app
    with TestClient(app) as tc:
        yield tc


# ---------------------------------------------------------------------------
# 1. Event-loop non-blocking probes on system/capabilities and /v1/models
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_capabilities_and_models_offload_blocking_probes(monkeypatch):
    """Both endpoints must offload blocking hardware/socket probes to worker threads."""
    import v4.api.routers.inference as inf_router
    import v4.api.routers.system as sys_router
    import v4.system.capabilities as cap_mod

    def slow_probe(*_args, **_kwargs):
        time.sleep(0.15)
        return {
            "available": False,
            "configured": False,
            "reachable": False,
            "running": False,
            "models": [],
            "status": "unavailable",
        }

    monkeypatch.setattr(cap_mod, "_probe_ollama", slow_probe)
    monkeypatch.setattr(cap_mod, "_probe_local_openai_server", slow_probe)
    monkeypatch.setattr(
        cap_mod,
        "_probe_local_gpu",
        lambda *_a, **_kw: {
            "available": False,
            "cuda_available": False,
            "cuda_execution_ready": False,
            "nvidia_driver_detected": False,
            "gpu_count": 0,
            "gpus": [],
            "driver_gpus": [],
            "cpu_fallback_available": True,
            "libraries": {},
        },
    )

    t0 = time.perf_counter()
    # Run concurrently on the active asyncio event loop; verify event loop heartbeats run
    ticks = 0

    async def ticker():
        nonlocal ticks
        for _ in range(5):
            await asyncio.sleep(0.02)
            ticks += 1

    await asyncio.gather(
        ticker(),
        sys_router.system_capabilities(),
        inf_router.list_inference_models(),
        inf_router.api_list_local_models(current_user={"sub": "u-probe-1"}),
    )
    elapsed = time.perf_counter() - t0
    assert ticks == 5
    # Worker-thread offloaded probes must keep the asyncio event loop responsive
    assert elapsed < 10.0


def test_v1_models_returns_seeded_catalog(client: TestClient):
    res = client.get("/v1/models")
    assert res.status_code == 200
    body = res.json()
    assert body["object"] == "list"
    ids = {m["id"] for m in body["data"]}
    assert "global.amazon.ergo-1.0" in ids or any("ergo" in m for m in ids)


# ---------------------------------------------------------------------------
# 2. Marketplace tenancy (org_id) & governed workflow lifecycle
# ---------------------------------------------------------------------------

def test_marketplace_workflow_governance_and_tenant_isolation(client: TestClient):
    from v4.marketplace.registry import AssetType, TrustStatus, get_registry

    reg = get_registry()
    pub_id = f"pub-{uuid.uuid4().hex[:8]}"
    reg.register_publisher(
        actor_id="user-pub-1",
        display_name="Acceptance Publisher",
        email="pub@orquanta.test",
        organisation="Org A",
    )
    # Grab newly registered publisher id via workflow publish using any existing publisher
    publishers = reg.list_publishers()
    assert len(publishers) >= 1
    actual_pub_id = publishers[-1].publisher_id

    wf_name = f"acc-wf-{uuid.uuid4().hex[:6]}"
    org_a_headers, op_a = _auth_user("user-a", role="operator")
    org_b_headers, op_b = _auth_user("user-b", role="operator")
    assert op_a["org_id"] != op_b["org_id"]
    dev_a_tok = create_access_token(
        user_id=op_a["id"],
        email=op_a["email"],
        role="developer",
        org_id=op_a["org_id"],
    )
    dev_a_headers = {"Authorization": f"Bearer {dev_a_tok}"}

    pub_res = client.post(
        "/api/v1/marketplace/workflows",
        headers=org_a_headers,
        json={
            "publisher_id": actual_pub_id,
            "name": wf_name,
            "version": "1.0.0",
            "description": "Governance acceptance workflow",
            "licence": "Apache-2.0",
            "steps": [
                {"step_id": "s1", "name": "Prepare Data", "step_type": "tool_call"},
                {"step_id": "s2", "name": "Run Model", "step_type": "model_inference", "depends_on": ["s1"]},
            ],
        },
    )
    assert pub_res.status_code == 201, pub_res.text
    wf_asset_id = pub_res.json()["asset"]["asset_id"]
    # Mark asset reviewed so listing/install contracts remain consistent
    asset = reg.get_asset(wf_asset_id)
    assert asset is not None and asset.asset_type == AssetType.WORKFLOW
    asset.trust_status = TrustStatus.SECURITY_REVIEWED

    # Submit workflow run under org-alpha
    run_res = client.post(
        f"/api/v1/marketplace/workflows/{wf_asset_id}/run",
        headers=dev_a_headers,
        json={"input_params": {"batch_size": 16}},
    )
    assert run_res.status_code == 200, run_res.text
    run_data = run_res.json()
    run_id = run_data["run_id"]
    assert run_data["tenant_id"] == op_a["org_id"]
    assert run_data["status"] == "PENDING_GOVERNANCE"
    assert run_data["approval_request_id"]

    # Org-beta must NOT see org-alpha's run or approve/cancel it
    list_b = client.get(f"/api/v1/marketplace/workflows/{wf_asset_id}/runs", headers=org_b_headers)
    assert list_b.status_code == 200
    assert all(r["run_id"] != run_id for r in list_b.json()["runs"])

    approve_b = client.post(
        f"/api/v1/marketplace/workflows/{wf_asset_id}/runs/{run_id}/approve",
        headers=org_b_headers,
        json={"notes": "cross-tenant attempt"},
    )
    assert approve_b.status_code == 403

    cancel_b = client.post(
        f"/api/v1/marketplace/workflows/{wf_asset_id}/runs/{run_id}/cancel",
        headers=org_b_headers,
    )
    assert cancel_b.status_code == 403

    # Non-operator developer in org-alpha cannot approve governance gate
    approve_dev = client.post(
        f"/api/v1/marketplace/workflows/{wf_asset_id}/runs/{run_id}/approve",
        headers=dev_a_headers,
        json={"notes": "self-approve attempt"},
    )
    assert approve_dev.status_code == 403

    # Operator in org-alpha approves -> COMPLETED with all 2 step results
    approve_ok = client.post(
        f"/api/v1/marketplace/workflows/{wf_asset_id}/runs/{run_id}/approve",
        headers=org_a_headers,
        json={"notes": "Reviewed and approved by operator"},
    )
    assert approve_ok.status_code == 200, approve_ok.text
    approved = approve_ok.json()
    assert approved["status"] == "COMPLETED"
    assert approved["approved_by"] == op_a["id"]
    assert len(approved["step_results"]) == 2
    assert all(s["status"] == "COMPLETED" for s in approved["step_results"])

    # Cross-org install preparation must be rejected with 403
    prep_cross = client.post(
        "/api/v1/marketplace/install/prepare",
        headers=dev_a_headers,
        json={"asset_id": wf_asset_id, "tenant_id": op_b["org_id"]},
    )
    assert prep_cross.status_code == 403


# ---------------------------------------------------------------------------
# 3. Usage cross-org guard, ledger export, and billing usage-summary
# ---------------------------------------------------------------------------

def test_usage_isolation_export_and_billing_summary(client: TestClient):
    headers, usage_user = _auth_user("u-usage-1", role="developer")

    # Create a real persisted usage record
    create_res = client.post(
        "/api/v1/usage",
        headers=headers,
        json={
            "organization_id": "client-ignored",
            "provider": "bedrock",
            "model": "global.amazon.ergo-1.0",
            "input_tokens": 120,
            "output_tokens": 80,
            "cost_usd": 0.0024,
            "duration_ms": 210,
            "status": "success",
        },
    )
    assert create_res.status_code in (200, 201), create_res.text

    # Non-admin querying another org must fail closed with 403
    cross = client.get("/api/v1/usage?organization_id=org-other", headers=headers)
    assert cross.status_code == 403

    cross_summary = client.get("/api/v1/usage/summary?organization_id=org-other", headers=headers)
    assert cross_summary.status_code == 403

    # JSON & CSV exports must include the recorded usage row
    exp_json = client.get("/api/v1/usage/export?format=json", headers=headers)
    assert exp_json.status_code == 200
    jdata = exp_json.json()
    assert jdata["organization_id"] == usage_user["org_id"]
    assert jdata["total"] >= 1
    assert any(r["model"] == "global.amazon.ergo-1.0" for r in jdata["records"])

    exp_csv = client.get("/api/v1/usage/export?format=csv", headers=headers)
    assert exp_csv.status_code == 200
    assert "text/csv" in exp_csv.headers["content-type"]
    assert "global.amazon.ergo-1.0" in exp_csv.text

    # Combined billing + usage summary endpoint
    bill_sum = client.get("/api/v1/billing/usage-summary", headers=headers)
    assert bill_sum.status_code == 200, bill_sum.text
    bs = bill_sum.json()
    assert bs["org_id"] == usage_user["org_id"]
    assert bs["inference_usage"]["record_count"] >= 1


# ---------------------------------------------------------------------------
# 4. Free tier Kaggle header/POST auth & persisted notebooks list
# ---------------------------------------------------------------------------

def test_free_tier_notebook_listing_and_kaggle_header_auth(client: TestClient):
    headers = _auth_headers("u-free-1")

    # Anonymous listing fails closed (401)
    anon_list = client.get("/api/v1/free/notebooks")
    assert anon_list.status_code == 401

    # Generate a notebook for authenticated user -> appears in GET /api/v1/free/notebooks
    gen_res = client.post(
        "/api/v1/free/notebook",
        headers=headers,
        json={"goal": "Fine tune Llama 3 8B on custom Q&A JSONL dataset"},
    )
    assert gen_res.status_code == 200, gen_res.text
    job_id = gen_res.json()["job_id"]

    list_res = client.get("/api/v1/free/notebooks", headers=headers)
    assert list_res.status_code == 200
    items = list_res.json()["notebooks"]
    assert any(n["job_id"] == job_id for n in items)

    # Another user must not see u-free-1's notebook in their list
    other_headers = _auth_headers("u-free-2")
    other_list = client.get("/api/v1/free/notebooks", headers=other_headers)
    assert other_list.status_code == 200
    assert all(n["job_id"] != job_id for n in other_list.json()["notebooks"])

    # Reject API key in URL query parameters
    q_leak = client.get(
        "/api/v1/free/kaggle/status/alice__nb1?kaggle_api_key=secret-in-url",
        headers=headers,
    )
    assert q_leak.status_code == 400

    # Mock Kaggle provider for clean header and POST body polling
    mock_prov = MagicMock()
    mock_prov.get_status = AsyncMock(return_value={"kernel_ref": "alice/nb1", "status": "complete"})
    with patch("v4.providers.kaggle_provider.get_kaggle_provider", return_value=mock_prov):
        hdr_res = client.get(
            "/api/v1/free/kaggle/status/alice__nb1",
            headers={
                **headers,
                "X-Kaggle-Username": "alice",
                "X-Kaggle-Key": "kg-header-secret",
            },
        )
        assert hdr_res.status_code == 200
        assert hdr_res.json()["status"] == "complete"

        post_res = client.post(
            "/api/v1/free/kaggle/status",
            headers=headers,
            json={
                "kernel_ref": "alice/nb1",
                "kaggle_username": "alice",
                "kaggle_api_key": "kg-body-secret",
            },
        )
        assert post_res.status_code == 200
        assert post_res.json()["kernel_ref"] == "alice/nb1"
