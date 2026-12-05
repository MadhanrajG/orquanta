"""OrQuanta 2.0 — CTO Hardening & Production Readiness Regression Suite.

Validates:
1. OpenAI-compatible POST /v1/chat/completions with stream=True returns SSE stream.
2. SafetyGovernor emergency stop blocks inference + gateway records tenant-scoped audit entries.
3. GET /api/v1/audit enforces tenant isolation (non-admins cannot see other orgs' entries).
4. GET /admin/health returns real runtime metrics without hardcoded p99/error/uptime fakes.
5. Honest GPU pricing & availability (fallback/mock rows marked is_live=False / reference_only;
   CoreWeaveProvider.check_availability returns available=False when unconfigured).
6. StripeBilling dynamic meter config & invoice.* metadata org resolution.
7. require_production_config() rejects ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=true.
8. v4.database.migrate normalises async/sync PostgreSQL & SQLite URLs and runs upgrades cleanly.
9. GET /api/v1/provider-health is mounted and fails closed without auth.
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


def _make_token(email: str, role: str = "developer") -> tuple[str, dict]:
    try:
        register_user(email=email, password="StrongPassword!123", name="Hardening User")
    except ValueError:
        pass
    u = authenticate_user(email, "StrongPassword!123")
    assert u is not None
    effective_org = u.get("organization_id") or u.get("org_id") or "org-default"
    token = create_access_token(
        user_id=u["id"],
        email=u["email"],
        role=role,
        org_id=effective_org,
    )
    return token, {**u, "org_id": effective_org}


def test_v1_chat_completions_honours_stream_true():
    token, _ = _make_token(f"stream-{uuid.uuid4().hex[:6]}@orquanta.test")
    with TestClient(app) as client:
        res = client.post(
            "/v1/chat/completions",
            json={
                "model": "llama-3.1-8b-groq",
                "messages": [{"role": "user", "content": "Say hello"}],
                "stream": True,
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        assert "text/event-stream" in res.headers.get("content-type", "")
        assert "data: [DONE]" in res.text


def test_inference_enforces_safety_governor_emergency_stop_and_audits():
    from v4.agents.safety_governor import get_governor

    gov = get_governor()
    token, user = _make_token(f"gov-inf-{uuid.uuid4().hex[:6]}@orquanta.test")
    org_id = user["org_id"]
    with TestClient(app) as client:
        # Normal inference records a tenant-scoped audit entry
        ok_res = client.post(
            "/v1/chat/completions",
            json={
                "model": "llama-3.1-8b-groq",
                "messages": [{"role": "user", "content": "Audit check"}],
                "stream": False,
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert ok_res.status_code == 200
        org_entries = gov.get_audit_log(agent_filter="inference_gateway", organization_id=org_id)
        assert any(e["organization_id"] == org_id and e["outcome"] == "success" for e in org_entries)

        # Emergency stop halts inference immediately
        gov.trigger_emergency_stop("Unit test halt")
        try:
            blocked = client.post(
                "/v1/chat/completions",
                json={
                    "model": "llama-3.1-8b-groq",
                    "messages": [{"role": "user", "content": "Should be blocked"}],
                    "stream": False,
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            assert blocked.status_code == 503
            assert "emergency stop" in blocked.json()["detail"].lower()
        finally:
            gov._emergency_stop = False
            gov._stop_reason = ""


def test_audit_endpoint_enforces_tenant_isolation():
    from v4.agents.safety_governor import get_governor

    gov = get_governor()
    tok_a, user_a = _make_token(f"a-{uuid.uuid4().hex[:6]}@orquanta.test", role="developer")
    tok_b, user_b = _make_token(f"b-{uuid.uuid4().hex[:6]}@orquanta.test", role="developer")
    tok_admin, _ = _make_token(f"adm-{uuid.uuid4().hex[:6]}@orquanta.test", role="admin")
    org_a = user_a["org_id"]
    org_b = user_b["org_id"]
    assert org_a != org_b

    gov.record_audit(
        agent_name="test_agent",
        action="secret_org_b_action",
        reasoning="Org B private action",
        payload={"secret": "only-b"},
        organization_id=org_b,
    )
    gov.record_audit(
        agent_name="test_agent",
        action="org_a_action",
        reasoning="Org A own action",
        payload={"ok": True},
        organization_id=org_a,
    )

    with TestClient(app) as client:
        res_a = client.get("/api/v1/audit?limit=100", headers={"Authorization": f"Bearer {tok_a}"})
        assert res_a.status_code == 200
        actions_a = [e["action"] for e in res_a.json()["entries"]]
        assert "org_a_action" in actions_a
        assert "secret_org_b_action" not in actions_a

        res_admin = client.get("/api/v1/audit?limit=200", headers={"Authorization": f"Bearer {tok_admin}"})
        assert res_admin.status_code == 200
        actions_admin = [e["action"] for e in res_admin.json()["entries"]]
        assert "secret_org_b_action" in actions_admin


def test_admin_health_reports_real_runtime_metrics_not_hardcoded_fakes():
    tok_admin, _ = _make_token(f"adm-h-{uuid.uuid4().hex[:6]}@orquanta.test", role="admin")
    with TestClient(app) as client:
        res = client.get("/admin/health", headers={"Authorization": f"Bearer {tok_admin}"})
        assert res.status_code == 200
        api_info = res.json()["api"]
        assert "uptime_seconds" in api_info
        assert "errors_last_hour" in api_info
        assert "errors_total" in api_info
        assert "p99_latency_ms" not in api_info
        assert "uptime_pct" not in api_info


@pytest.mark.asyncio
async def test_honest_pricing_and_coreweave_availability():
    from v4.api.routers.pricing import _lambda_fallback, _runpod_fallback, _vastai_fallback, _aws_spot_fallback
    from v4.providers.coreweave_provider import CoreWeaveProvider

    for fn in (_lambda_fallback, _runpod_fallback, _vastai_fallback, _aws_spot_fallback):
        rows = fn()
        assert rows
        for row in rows:
            assert row.is_live is False
            assert row.availability == "reference_only"
            assert row.data_source == "reference_catalog"

    with patch.dict(os.environ, {"COREWEAVE_API_KEY": ""}, clear=False):
        cw = CoreWeaveProvider()
        avail = await cw.check_availability("H100", "ORD1")
        assert avail["available"] is False
        assert avail["is_live"] is False

    with TestClient(app) as client:
        res = client.get("/providers/prices?gpu_type=A100")
        assert res.status_code == 200
        body = res.json()
        assert body["is_live"] is False
        assert body["mode"] == "mock"
        assert all(p["availability"] == "mock_simulated" and p["is_live"] is False for p in body["prices"])


@pytest.mark.asyncio
async def test_stripe_dynamic_meter_and_invoice_org_resolution():
    from v4.billing.stripe_integration import StripeBilling, SubscriptionInfo

    billing = StripeBilling()
    with patch.dict(
        os.environ,
        {"STRIPE_SECRET_KEY": "sk_test_dynamic_123", "STRIPE_USAGE_METER_ID": "mtr_test_456"},
        clear=False,
    ):
        billing._client._post = AsyncMock(return_value={"id": "me_1"})
        await billing.record_gpu_usage("org-dyn", "cus_123", gpu_hours=2.5)
        billing._client._post.assert_awaited_once()
        path_called, payload_sent = billing._client._post.call_args[0]
        assert path_called == "/billing/meter_events"
        assert payload_sent["payload[org_id]"] == "org-dyn"
        assert payload_sent["payload[value]"] == "250"

    sub = SubscriptionInfo(
        org_id="org-inv-1",
        stripe_customer_id="cus_inv",
        stripe_subscription_id="sub_inv",
        plan="pro",
        status="active",
        trial_end=None,
        current_period_end="2026-12-31T00:00:00Z",
    )
    billing._subscriptions["org-inv-1"] = sub
    billing._client._key = "sk_test_123"
    with patch.dict(os.environ, {"STRIPE_WEBHOOK_SECRET": "whsec_test"}, clear=False):
        fake_event = {
            "id": "evt_inv_fail_1",
            "type": "invoice.payment_failed",
            "created": 1700000100,
            "data": {
                "object": {
                    "id": "in_1",
                    "customer": "cus_inv",
                    "subscription_details": {"metadata": {"org_id": "org-inv-1"}},
                }
            },
        }
        with patch("stripe.Webhook.construct_event", return_value=fake_event):
            out = await billing.handle_webhook(b"{}", "t=1,v1=sig")
            assert out["received"] is True
            assert billing._subscriptions["org-inv-1"].status == "past_due"


def test_startup_validator_rejects_in_memory_revocation_in_production():
    from cryptography.fernet import Fernet
    from v4.startup_validator import require_production_config

    good = {
        "DATABASE_URL": "postgresql://u:p@db.internal:5432/orquanta",
        "REDIS_URL": "redis://r:6379/0",
        "JWT_SECRET_KEY": "k" * 48,
        "ORQUANTA_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "CORS_ORIGINS": "https://orquanta.com",
    }
    assert require_production_config(good) == []
    bad = require_production_config({**good, "ORQUANTA_LOCAL_IN_MEMORY_REVOCATION": "true"})
    assert any("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION" in p for p in bad)


def test_database_migrate_url_normalisation_and_sqlite_upgrade():
    from v4.database.migrate import run_migrations, to_sync_alembic_url

    assert to_sync_alembic_url("postgresql+asyncpg://u:p@h:5432/db") == "postgresql+psycopg2://u:p@h:5432/db"
    assert to_sync_alembic_url("postgres://u:p@h:5432/db?sslmode=require") == "postgresql+psycopg2://u:p@h:5432/db?sslmode=require"
    assert to_sync_alembic_url("sqlite+aiosqlite:///./test.db") == "sqlite:///./test.db"

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = os.path.join(tmpdir, "mig_check.db")
        scheme = run_migrations(revision="head", database_url=f"sqlite+aiosqlite:///{db_file}")
        assert scheme == "sqlite"
        assert os.path.isfile(db_file)


def test_provider_health_router_mounted_and_auth_gated():
    tok, _ = _make_token(f"ph-{uuid.uuid4().hex[:6]}@orquanta.test")
    with TestClient(app) as client:
        unauth = client.get("/api/v1/provider-health")
        assert unauth.status_code == 401
        auth_res = client.get("/api/v1/provider-health", headers={"Authorization": f"Bearer {tok}"})
        assert auth_res.status_code == 200
        assert "providers" in auth_res.json()
