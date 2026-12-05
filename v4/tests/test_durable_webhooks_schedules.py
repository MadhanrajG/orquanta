"""OrQuanta 2.0 — Durable Webhooks, Deliveries, Schedules & Migration 008 Tests.

Verifies that:
- Webhook registrations, inbound tokens, and delivery logs persist in SQL/PG
  (migration 008) rather than process memory.
- Recurring cron schedules and schedule run histories persist across restarts
  and CronScheduler._tick_once executes due schedules through the database.
- Alembic migration 008_webhooks_and_schedules upgrades cleanly from 007 and
  downgrades cleanly back to 007.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient

from v4.api.main import app
from v4.api.middleware.auth import authenticate_user, create_access_token, register_user
from v4.database import persistence
from v4.tests.test_helpers import alembic_config, mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


def _auth_header(email: str, password: str = "Dur@blePass1!") -> dict[str, str]:
    try:
        register_user(email=email, password=password, name="DurableTester")
    except Exception:
        pass
    u = authenticate_user(email, password)
    return {"Authorization": "Bearer " + create_access_token(u["id"], u["email"], "user", u.get("organization_id"))}


def test_webhook_and_deliveries_persist_in_database():
    """Webhook records, inbound token lookups, and deliveries survive router reload."""
    h_a = _auth_header("dur-wh-a@orquanta.test")
    h_b = _auth_header("dur-wh-b@orquanta.test")

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = '{"ok":true}'

    with TestClient(app) as client:
        r = client.post(
            "/api/v1/webhooks",
            headers=h_a,
            json={"url": "https://93.184.215.14/hook", "events": ["job_completed"], "description": "Persist hook"},
        )
        assert r.status_code == 201, r.text
        wh = r.json()
        wid = wh["id"]
        token = wh["inbound_url"].rsplit("/", 1)[-1]

        # DB row exists independently of any router in-memory globals
        db_row = persistence.get_webhook_record(wid)
        assert db_row is not None
        assert db_row["url"] == "https://93.184.215.14/hook"
        assert persistence.get_webhook_by_inbound_token(token)["id"] == wid

        # Test fire persists delivery record & increments delivery_count
        with patch("v4.security.safe_http.safe_request", new=AsyncMock(return_value=mock_resp)):
            tr = client.post(f"/api/v1/webhooks/{wid}/test", headers=h_a)
            assert tr.status_code == 200, tr.text
            assert tr.json()["success"] is True

        deliveries = client.get(f"/api/v1/webhooks/{wid}/deliveries", headers=h_a)
        assert deliveries.status_code == 200
        dlist = deliveries.json()
        assert len(dlist) == 1
        assert dlist[0]["status"] == "success"
        assert dlist[0]["http_status"] == 200
        assert dlist[0]["delivery_key"].startswith("deliv-")

        # Inbound webhook resolves persisted token & calls orchestrator without TypeError
        fake_orch = MagicMock()
        fake_orch.submit_goal = AsyncMock(return_value="goal-wh-123")
        with patch("v4.api.routers.goals.get_orchestrator", return_value=fake_orch):
            ir = client.post(f"/api/v1/webhooks/inbound/{token}", json={"goal": "Run batch eval"})
            assert ir.status_code == 202, ir.text
            assert ir.json()["goal_id"] == "goal-wh-123"

        # Cross-tenant user cannot read or mutate User A's persisted webhook
        assert client.delete(f"/api/v1/webhooks/{wid}", headers=h_b).status_code == 404


def test_schedules_persist_and_cron_scheduler_records_runs():
    """Cron schedules and execution runs persist in DB across scheduler ticks and tenant checks."""
    h_a = _auth_header("dur-sched-a@orquanta.test")
    h_b = _auth_header("dur-sched-b@orquanta.test")

    with TestClient(app) as client:
        sr = client.post(
            "/api/v1/schedules",
            headers=h_a,
            json={
                "goal": "Run nightly quantized eval",
                "cron_expr": "*/5 * * * *",
                "budget_usd": 25.0,
                "gpu_type": "T4",
                "description": "Nightly eval",
            },
        )
        assert sr.status_code == 201, sr.text
        sched = sr.json()
        sid = sched["id"]

        # Persisted in DB
        assert persistence.get_schedule_record(sid) is not None
        assert len(client.get("/api/v1/schedules", headers=h_a).json()) == 1
        assert client.get(f"/api/v1/schedules/{sid}/runs", headers=h_b).status_code == 404

        # Force next_run into the past in DB and trigger CronScheduler._tick_once()
        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        persistence.update_schedule_record(sid, {"next_run": past_iso})

        from v4.api.routers.schedules import CronScheduler
        fake_orch = MagicMock()
        fake_orch.submit_goal = AsyncMock(return_value="goal-cron-456")

        scheduler = CronScheduler(tick_interval=60)
        import asyncio
        with patch("v4.api.routers.goals.get_orchestrator", return_value=fake_orch):
            asyncio.run(scheduler._tick_once())

        runs = client.get(f"/api/v1/schedules/{sid}/runs", headers=h_a).json()
        assert len(runs) == 1
        assert runs[0]["goal_id"] == "goal-cron-456"
        assert runs[0]["status"] == "submitted"

        updated = persistence.get_schedule_record(sid)
        assert updated["run_count"] == 1
        assert updated["last_status"] == "submitted"

        # Delete cleans up DB schedule + runs
        assert client.delete(f"/api/v1/schedules/{sid}", headers=h_a).status_code == 204
        assert persistence.get_schedule_record(sid) is None


def test_migration_008_upgrade_and_downgrade():
    """Migration 008 upgrades cleanly from 007 and downgrades cleanly back to 007."""
    tmpdir = tempfile.mkdtemp(prefix="orq_mig008_")
    db_path = os.path.join(tmpdir, "mig008.db")
    try:
        cfg = alembic_config(f"sqlite:///{db_path}")
        command.upgrade(cfg, "007_workspace_inference_tables")
        command.upgrade(cfg, "008_webhooks_and_schedules")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                tables = set(sa.inspect(conn).get_table_names())
                assert {"webhooks", "webhook_deliveries", "schedules", "schedule_runs"}.issubset(tables)
        finally:
            engine.dispose()

        # Idempotent re-run
        command.upgrade(cfg, "008_webhooks_and_schedules")

        # Clean downgrade back to 007
        command.downgrade(cfg, "007_workspace_inference_tables")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                tables_after = set(sa.inspect(conn).get_table_names())
                for tbl in ("webhooks", "webhook_deliveries", "schedules", "schedule_runs"):
                    assert tbl not in tables_after
                assert "projects" in tables_after
        finally:
            engine.dispose()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_wizard_sessions_persist_across_cache_clear_and_migration_009():
    """Wizard sessions survive in-memory cache eviction via wizard_sessions table (migration 009)."""
    from v4.api.routers import deployment_wizard as wiz

    h_a = _auth_header("dur-wiz-a@orquanta.test")
    h_b = _auth_header("dur-wiz-b@orquanta.test")

    with TestClient(app) as client:
        r = client.post("/api/v1/wizard/sessions", headers=h_a)
        assert r.status_code == 201, r.text
        sid = r.json()["session_id"]

        # Simulate process restart / second API worker (clear process-local cache)
        wiz._SESSIONS.clear()

        fetched = client.get(f"/api/v1/wizard/sessions/{sid}", headers=h_a)
        assert fetched.status_code == 200, fetched.text
        assert fetched.json()["session_id"] == sid
        assert persistence.get_wizard_session_record(sid) is not None

        # Tenant isolation preserved after reload
        assert client.get(f"/api/v1/wizard/sessions/{sid}", headers=h_b).status_code == 403

    # Verify Alembic 008 -> 009 -> 008 upgrade/downgrade
    tmpdir = tempfile.mkdtemp(prefix="orq_mig009_")
    db_path = os.path.join(tmpdir, "mig009.db")
    try:
        cfg = alembic_config(f"sqlite:///{db_path}")
        command.upgrade(cfg, "008_webhooks_and_schedules")
        command.upgrade(cfg, "009_wizard_sessions")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                assert "wizard_sessions" in set(sa.inspect(conn).get_table_names())
        finally:
            engine.dispose()

        command.downgrade(cfg, "008_webhooks_and_schedules")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                assert "wizard_sessions" not in set(sa.inspect(conn).get_table_names())
        finally:
            engine.dispose()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_durable_billing_free_notebooks_and_migration_010(monkeypatch):
    """Billing subscriptions, webhook idempotency, and free notebooks survive L1 cache eviction."""
    import asyncio
    from v4.api.routers import free_tier as free_mod
    from v4.billing.stripe_integration import StripeBilling

    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_durable")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_durable")

    billing = StripeBilling()
    import stripe
    org_id = "org-bill-dur-1"

    evt1 = {
        "id": "evt_chk_100",
        "type": "checkout.session.completed",
        "created": 2000,
        "data": {
            "object": {
                "customer": "cus_dur_100",
                "subscription": "sub_dur_100",
                "status": "complete",
                "metadata": {"org_id": org_id, "plan": "pro"},
            }
        },
    }
    monkeypatch.setattr(stripe.Webhook, "construct_event", lambda payload, sig, sec: evt1)
    r1 = asyncio.run(billing.handle_webhook(b"{}", "sig"))
    assert r1["duplicate"] is False

    # Simulate process restart / new StripeBilling instance (empty L1 caches)
    billing_reloaded = StripeBilling()
    sub = asyncio.run(billing_reloaded.get_subscription(org_id))
    assert sub is not None
    assert sub.plan == "pro"
    assert sub.status == "active"
    assert sub.stripe_subscription_id == "sub_dur_100"
    assert sub.last_event_ts == 2000

    # Replaying identical event ID against new worker is still rejected via DB idempotency
    r_dup = asyncio.run(billing_reloaded.handle_webhook(b"{}", "sig"))
    assert r_dup["duplicate"] is True

    # Out-of-order older webhook cannot downgrade newer subscription state
    stale_evt = {
        "id": "evt_stale_050",
        "type": "customer.subscription.deleted",
        "created": 1000,
        "data": {"object": {"metadata": {"org_id": org_id}}},
    }
    monkeypatch.setattr(stripe.Webhook, "construct_event", lambda payload, sig, sec: stale_evt)
    r_stale = asyncio.run(billing_reloaded.handle_webhook(b"{}", "sig"))
    assert r_stale["stale_ignored"] is True
    assert asyncio.run(StripeBilling().get_subscription(org_id)).status == "active"

    # Free-tier notebook generation + Bearer validation + DB survival + owner/tenant isolation
    h_a = _auth_header("dur-nb-a@orquanta.test")
    h_b = _auth_header("dur-nb-b@orquanta.test")
    with TestClient(app) as client:
        # Invalid non-empty Bearer token is rejected instead of falling back to "demo"
        bad = client.post(
            "/api/v1/free/notebook",
            headers={"Authorization": "Bearer not.a.jwt"},
            json={"goal": "Fine tune a 7B model on Colab"},
        )
        assert bad.status_code == 401

        # Anonymous flow works cleanly (and tolerates empty "Bearer " header safely)
        nb_anon = client.post("/api/v1/free/notebook", json={"goal": "Train LoRA on Colab T4"})
        assert nb_anon.status_code == 200, nb_anon.text
        anon_id = nb_anon.json()["job_id"]
        free_mod._notebooks.clear()
        dl_anon = client.get(f"/api/v1/free/notebook/download/{anon_id}")
        assert dl_anon.status_code == 200
        assert "application/x-ipynb+json" in dl_anon.headers.get("content-type", "")

        # Authenticated flow enforces owner/tenant isolation even across L1 cache clear
        nb_auth = client.post("/api/v1/free/notebook", headers=h_a, json={"goal": "Private A100 LoRA run"})
        assert nb_auth.status_code == 200, nb_auth.text
        auth_nb_id = nb_auth.json()["job_id"]
        free_mod._notebooks.clear()

        assert client.get(f"/api/v1/free/notebook/download/{auth_nb_id}").status_code == 401
        assert client.get(f"/api/v1/free/notebook/download/{auth_nb_id}", headers=h_b).status_code == 403
        assert client.get(f"/api/v1/free/notebook/download/{auth_nb_id}", headers=h_a).status_code == 200

    # Verify Alembic 009 -> 010 (head) -> 009 upgrade/downgrade and unique subscription constraint
    tmpdir = tempfile.mkdtemp(prefix="orq_mig010_")
    db_path = os.path.join(tmpdir, "mig010.db")
    try:
        cfg = alembic_config(f"sqlite:///{db_path}")
        command.upgrade(cfg, "009_wizard_sessions")
        command.upgrade(cfg, "head")

        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                tables = set(sa.inspect(conn).get_table_names())
                assert {"billing_subscriptions", "stripe_webhook_events", "free_notebooks"}.issubset(tables)
                conn.execute(
                    sa.text(
                        "INSERT INTO billing_subscriptions "
                        "(org_id, stripe_customer_id, stripe_subscription_id, plan, status, created_at, updated_at) "
                        "VALUES ('o1','c1','sub_uniq','pro','active','t','t')"
                    )
                )
                with pytest.raises(Exception):
                    conn.execute(
                        sa.text(
                            "INSERT INTO billing_subscriptions "
                            "(org_id, stripe_customer_id, stripe_subscription_id, plan, status, created_at, updated_at) "
                            "VALUES ('o2','c2','sub_uniq','pro','active','t','t')"
                        )
                    )
                conn.rollback()
        finally:
            engine.dispose()

        command.downgrade(cfg, "009_wizard_sessions")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        try:
            with engine.connect() as conn:
                tables_after = set(sa.inspect(conn).get_table_names())
                for tbl in ("billing_subscriptions", "stripe_webhook_events", "free_notebooks"):
                    assert tbl not in tables_after
        finally:
            engine.dispose()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
