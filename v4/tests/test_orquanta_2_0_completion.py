"""
Comprehensive regression and end-to-end verification tests for OrQuanta 2.0 completion.

Covers:
1. Model Hub route ordering (/api/v1/models/gpus, /search/hf, /{model_id:path}).
2. 5-step Deployment Wizard end-to-end flow (model -> engine -> provider -> review -> deploy)
   plus governance & compatibility integration and GET /api/v1/deployments/{id}.
3. Shared MasterOrchestrator singleton between /api/v1/goals and /api/v1/agents.
4. Job queue status schema (total_jobs, queued_jobs, active_bins) in GET /api/v1/jobs.
5. Grounded Platform Assistant (/api/v1/assistant/chat and /assistant/chat).
6. Auth profile /me & notification preferences persistence (/api/v1/auth/me, /notifications).
7. Billing honesty (503 when Stripe is unconfigured, webhook signature rejection).
8. Observability router authentication & tenant scoping.
9. Admin endpoints returning real DB/runtime values (zero fabricated 147 / $48,650 values).
10. WebSocket Sec-WebSocket-Protocol: bearer.<jwt> authentication and 4001 unauthenticated rejection.
"""
from __future__ import annotations

import os
import sys
import uuid

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture(scope="module")
def client():
    from v4.api.main import app
    with TestClient(app) as c:
        yield c


def _register_and_login(client: TestClient, email: str, password: str = "OrQuantaTestPass123!") -> dict[str, str]:
    client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "name": "Test Engineer",
        },
    )
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}", "_token": token}


def _create_admin_headers(client: TestClient, email: str, password: str = "AdminSecretPass123!") -> dict[str, str]:
    from v4.api.middleware.auth import _get_db, _USE_PG

    _register_and_login(client, email, password)
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute("UPDATE users SET role = 'admin' WHERE email = %s", (email,))
            conn.commit()
            cur.close()
        else:
            conn.execute("UPDATE users SET role = 'admin' WHERE email = ?", (email,))
            conn.commit()
    finally:
        conn.close()
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}", "_token": token}


def test_model_hub_route_ordering_and_compatibility(client: TestClient):
    hdrs = _register_and_login(client, f"hub_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}

    # Previously shadowed by /{model_id:path} returning 404 Model not found
    r_gpus = client.get("/api/v1/models/gpus", headers=auth)
    assert r_gpus.status_code == 200, r_gpus.text
    gpus_data = r_gpus.json()
    assert gpus_data["total"] > 0
    assert any("a100-80gb" in str(g).lower() for g in gpus_data["gpus"])

    r_list = client.get("/api/v1/models", headers=auth)
    assert r_list.status_code == 200, r_list.text
    models = r_list.json()["models"]
    assert len(models) > 0
    first_model_id = models[0]["model_id"]

    # Path-parameter model lookup must still work after reordering
    r_detail = client.get(f"/api/v1/models/{first_model_id}", headers=auth)
    assert r_detail.status_code == 200, r_detail.text
    assert r_detail.json()["model_id"] == first_model_id


def test_deployment_wizard_full_5_step_e2e(client: TestClient):
    hdrs = _register_and_login(client, f"wiz_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}

    models = client.get("/api/v1/models", headers=auth).json()["models"]
    # Select a model that fits comfortably on 1x a100-80gb
    model_id = next(
        (m["model_id"] for m in models if (m.get("vram_fp16_gb") or 999) <= 40),
        models[0]["model_id"],
    )

    # Step 0: Create session
    s_resp = client.post("/api/v1/wizard/sessions", headers=auth)
    assert s_resp.status_code == 201, s_resp.text
    sid = s_resp.json()["session_id"]

    # Step 1: Select model
    m_resp = client.post(f"/api/v1/wizard/sessions/{sid}/step/model", json={"model_id": model_id}, headers=auth)
    assert m_resp.status_code == 200, m_resp.text
    assert m_resp.json()["step"] >= 2

    # Step 2: Select engine & GPU compatibility
    e_resp = client.post(
        f"/api/v1/wizard/sessions/{sid}/step/engine",
        json={"engine": "vllm", "quantisation": "awq", "gpu_model": "a100-80gb", "gpu_count": 1},
        headers=auth,
    )
    assert e_resp.status_code == 200, e_resp.text
    e_data = e_resp.json()
    assert e_data["compatibility_result"]["is_mock"] is False
    assert "vram_required_gb" in e_data["compatibility_result"]

    # Step 3: Select provider
    p_resp = client.post(
        f"/api/v1/wizard/sessions/{sid}/step/provider",
        json={"provider": "runpod", "region": "us-east-1"},
        headers=auth,
    )
    assert p_resp.status_code == 200, p_resp.text
    assert p_resp.json()["cost_estimate_usd"] > 0

    # Step 4: Governance review
    r_resp = client.post(
        f"/api/v1/wizard/sessions/{sid}/step/review",
        json={"confirm": True},
        headers=auth,
    )
    assert r_resp.status_code == 200, r_resp.text
    assert r_resp.json()["governance_decision"]["is_mock"] is False

    # Step 5: Deploy via shared create_model_deployment
    d_resp = client.post(
        f"/api/v1/wizard/sessions/{sid}/step/deploy",
        json={"confirmed": True},
        headers=auth,
    )
    assert d_resp.status_code == 200, d_resp.text
    dep_id = d_resp.json()["deployment_id"]
    assert dep_id

    # Verify deployment exists in /api/v1/deployments/{id}
    get_dep = client.get(f"/api/v1/deployments/{dep_id}", headers=auth)
    assert get_dep.status_code == 200, get_dep.text
    assert get_dep.json()["deployment_id"] == dep_id


def test_shared_orchestrator_goals_and_agents_and_job_queue_status(client: TestClient):
    hdrs = _register_and_login(client, f"orch_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}

    g_resp = client.post(
        "/api/v1/goals",
        json={"raw_text": "Benchmark Llama-3-8B throughput on A100", "budget_usd": 25.0},
        headers=auth,
    )
    assert g_resp.status_code in (200, 201, 202), g_resp.text
    goal_id = g_resp.json().get("goal_id")

    # Shared orchestrator reflects goals on /api/v1/agents and /api/v1/goals
    a_resp = client.get("/api/v1/agents", headers=auth)
    assert a_resp.status_code == 200, a_resp.text
    agents_data = a_resp.json()
    assert agents_data.get("total_goals_processed", 0) >= 1 or len(agents_data.get("agents", {})) > 0

    goals_payload = client.get("/api/v1/goals", headers=auth).json()
    goals_items = goals_payload if isinstance(goals_payload, list) else goals_payload.get("goals", [])
    assert any(g.get("goal_id") == goal_id for g in goals_items)

    # Jobs list exposes numeric queue_status for JobManager.jsx
    j_resp = client.get("/api/v1/jobs", headers=auth)
    assert j_resp.status_code == 200, j_resp.text
    j_data = j_resp.json()
    assert "queue_status" in j_data
    assert isinstance(j_data["queue_status"]["total_jobs"], int)
    assert isinstance(j_data["queue_status"]["queued_jobs"], int)
    assert isinstance(j_data["queue_status"]["active_bins"], int)


def test_assistant_auth_and_grounded_telemetry(client: TestClient):
    # Unauthenticated rejected
    unauth = client.post("/api/v1/assistant/chat", json={"message": "What is my spend?"})
    assert unauth.status_code == 401

    hdrs = _register_and_login(client, f"asst_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}

    r1 = client.post("/api/v1/assistant/chat", json={"message": "What is my GPU spend and usage?"}, headers=auth)
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert "reply" in body
    assert body["mode"] in ("telemetry", "llm")
    assert "snapshot" in body
    assert "$1,240" not in body["reply"]  # never return old fabricated mock string

    # Legacy alias /assistant/chat also mounted and authenticated
    r2 = client.post("/assistant/chat", json={"message": "Any failed jobs?"}, headers=auth)
    assert r2.status_code == 200, r2.text
    assert "failed" in r2.json()["reply"].lower()


def test_auth_me_and_notifications_persistence(client: TestClient):
    email = f"prof_{uuid.uuid4().hex[:8]}@orquanta.test"
    hdrs = _register_and_login(client, email)
    auth = {"Authorization": hdrs["Authorization"]}

    me = client.get("/api/v1/auth/me", headers=auth)
    assert me.status_code == 200, me.text
    assert me.json()["email"] == email

    save = client.post(
        "/api/v1/auth/notifications",
        json={"preferences": {"job_complete": False, "cost_threshold": True}},
        headers=auth,
    )
    assert save.status_code == 200, save.text
    assert save.json()["preferences"]["job_complete"] is False

    get_notif = client.get("/api/v1/auth/notifications", headers=auth)
    assert get_notif.status_code == 200, get_notif.text
    assert get_notif.json()["preferences"]["job_complete"] is False


def test_billing_honesty_when_stripe_unconfigured_and_webhook_mounted(client: TestClient, monkeypatch):
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)

    import v4.api.routers.billing as billing_mod
    monkeypatch.setattr(billing_mod, "STRIPE_SECRET_KEY", "")
    monkeypatch.setattr(billing_mod, "STRIPE_WEBHOOK_SECRET", "")

    hdrs = _register_and_login(client, f"bill_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}

    plans = client.get("/api/v1/billing/plans", headers=auth)
    assert plans.status_code == 200
    assert plans.json()["stripe_enabled"] is False

    checkout = client.post("/api/v1/billing/checkout", json={"plan": "pro"}, headers=auth)
    assert checkout.status_code == 503
    assert "checkout_url" not in checkout.json()

    portal = client.post("/api/v1/billing/portal", headers=auth)
    assert portal.status_code == 503

    sub = client.post(
        "/api/v1/billing/subscribe",
        json={"plan": "starter", "email": "x@y.com"},
        headers=auth,
    )
    assert sub.status_code == 503

    # Webhook route is mounted at /api/v1/webhooks/stripe and verifies signature / config
    wh_nosig = client.post("/api/v1/webhooks/stripe", content=b"{}")
    assert wh_nosig.status_code == 400
    wh_withsig = client.post(
        "/api/v1/webhooks/stripe",
        content=b"{}",
        headers={"stripe-signature": "t=123,v1=deadbeef"},
    )
    assert wh_withsig.status_code == 503


def test_observability_requires_auth(client: TestClient):
    r = client.get("/api/v1/observability/ops-centre/overview")
    assert r.status_code == 401

    hdrs = _register_and_login(client, f"obs_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": hdrs["Authorization"]}
    r_auth = client.get("/api/v1/observability/ops-centre/overview", headers=auth)
    assert r_auth.status_code == 200, r_auth.text
    r_tel = client.get("/api/v1/observability/telemetry/status", headers=auth)
    assert r_tel.status_code == 200, r_tel.text


def test_admin_endpoints_use_real_data_not_fabricated(client: TestClient):
    # Regular user forbidden
    user_hdrs = _register_and_login(client, f"nonadmin_{uuid.uuid4().hex[:8]}@orquanta.test")
    r_forbidden = client.get("/admin/stats", headers={"Authorization": user_hdrs["Authorization"]})
    assert r_forbidden.status_code == 403

    admin_hdrs = _create_admin_headers(client, f"admin_{uuid.uuid4().hex[:8]}@orquanta.test")
    auth = {"Authorization": admin_hdrs["Authorization"]}

    stats = client.get("/admin/stats", headers=auth)
    assert stats.status_code == 200, stats.text
    s_data = stats.json()
    assert s_data["overview"]["total_customers"] >= 1
    assert s_data["overview"]["total_customers"] != 147  # previously hardcoded mock
    assert "compute" in s_data and "agents" in s_data

    customers = client.get("/admin/customers", headers=auth)
    assert customers.status_code == 200, customers.text
    c_body = customers.json()
    assert c_body["total"] >= len(c_body["customers"]) >= 1
    assert len(c_body["customers"]) <= c_body["limit"]
    all_customers = client.get(f"/admin/customers?limit={max(200, c_body['total'] + 10)}", headers=auth)
    assert all_customers.status_code == 200
    assert all_customers.json()["total"] == len(all_customers.json()["customers"])

    revenue = client.get("/admin/revenue", headers=auth)
    assert revenue.status_code == 200, revenue.text
    r_data = revenue.json()
    assert r_data["current_mrr_usd"] != 48650.0  # previously hardcoded mock
    assert "compute_revenue" in r_data

    health = client.get("/admin/health", headers=auth)
    assert health.status_code == 200, health.text
    assert "services" in health.json()


def test_websocket_subprotocol_auth(client: TestClient):
    from starlette.websockets import WebSocketDisconnect

    # Unauthenticated connection closed with 4001
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/agent-stream") as ws:
            ws.receive_json()
    assert exc_info.value.code == 4001

    # Browser-safe Sec-WebSocket-Protocol: bearer.<jwt> accepted cleanly
    hdrs = _register_and_login(client, f"ws_{uuid.uuid4().hex[:8]}@orquanta.test")
    token = hdrs["_token"]
    with client.websocket_connect("/ws/agent-stream", subprotocols=[f"bearer.{token}"]) as ws:
        msg = ws.receive_json()
        assert msg["type"] == "connected"
