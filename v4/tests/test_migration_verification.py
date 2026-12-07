"""
Task 1A & 1B: Alembic migration verification tests.

Tests:
  A. Clean install: fresh SQLite DB, upgrade base -> head, verify all tables/columns/indexes
  B. Existing DB upgrade: create DB at migration 001, upgrade to 002, verify data preserved
"""

import os
import sys
import sqlite3
import tempfile
import shutil

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from alembic.config import Config
from alembic import command
from alembic.script import ScriptDirectory


def _script_head() -> str:
    """Single head of the migration chain (fails if the chain has branched)."""
    from v4.tests.test_helpers import alembic_config
    heads = ScriptDirectory.from_config(alembic_config()).get_heads()
    assert len(heads) == 1, f"migration chain must have exactly one head, got {heads}"
    return heads[0]
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


def _make_cfg(db_url: str) -> Config:
    # Use absolute path to alembic.ini to work from any working directory
    alembic_ini_path = os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
    cfg = Config(alembic_ini_path)
    project_root = os.path.dirname(alembic_ini_path)
    cfg.set_main_option("script_location", os.path.join(project_root, "v4", "alembic"))
    cfg.set_main_option("prepend_sys_path", project_root)
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _get_all_tables(conn) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    return [r[0] for r in cur.fetchall()]


def _get_columns(conn, table: str) -> dict[str, dict]:
    cur = conn.execute(f"PRAGMA table_info({table})")
    return {r[1]: {"type": r[2], "notnull": r[3], "default": r[4], "pk": r[5]}
            for r in cur.fetchall()}


def _get_indexes(conn) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [r[0] for r in cur.fetchall()]


def _get_alembic_version(conn) -> str | None:
    cur = conn.execute("SELECT version_num FROM alembic_version")
    row = cur.fetchone()
    return row[0] if row else None


# Expected schema after full migration (001 through 010)
EXPECTED_TABLES = [
    "alembic_version", "api_keys", "audit_log", "billing_subscriptions",
    "cost_records", "free_notebooks", "goals", "instances", "job_events",
    "jobs", "metering_ledger", "organizations", "outbox_events", "schedules",
    "schedule_runs", "spot_price_history", "stripe_webhook_events", "users",
    "webhooks", "webhook_deliveries", "wizard_sessions",
]

EXPECTED_JOBS_COLUMNS = {
    "id", "organization_id", "user_id", "goal_id", "instance_id",
    "intent", "gpu_type", "gpu_count", "provider", "required_vram_gb",
    "max_cost_usd", "max_runtime_minutes", "priority_score", "status",
    "exit_code", "cost_incurred_usd", "duration_seconds", "logs_url",
    "artifacts", "gpu_peak_util_pct", "gpu_peak_mem_gb", "metadata",
    "created_at", "started_at", "completed_at",
    # From migration 002:
    "retry_count", "celery_task_id", "provider_job_id", "idempotency_key",
    "job_metadata", "failure_reason", "region", "hourly_rate_usd",
    "gpu_peak_util_pct", "gpu_peak_mem_gb", "script",
    # From migration 003:
    "last_heartbeat", "worker_lease_expiry",
    # From migration 004:
    "lease_generation",
}

EXPECTED_INDEXES = [
    "ix_job_events_job_id", "ix_job_events_created_at",
    "ix_outbox_events_published",
    "ix_jobs_org_idem", "ix_jobs_celery_task_id", "ix_jobs_provider_job_id",
    "ix_jobs_worker_lease_expiry", "ix_jobs_lease_generation",
    "ix_webhooks_user_id", "ix_webhooks_organization_id", "ix_webhooks_inbound_token",
    "ix_webhook_deliveries_webhook_id",
    "ix_schedules_user_id", "ix_schedules_organization_id",
    "ix_schedule_runs_schedule_id",
    "ix_wizard_sessions_user_id",
    "ix_wizard_sessions_org_id",
    "ix_metering_ledger_org_idem",
    "ix_metering_ledger_org_created",
    "ix_billing_subscriptions_customer_id",
    "ix_stripe_webhook_events_org_id",
    "ix_free_notebooks_user_id", "ix_free_notebooks_org_id",
]


def test_clean_install():
    """Task 1A: Fresh SQLite DB, upgrade base -> head, verify everything."""
    print("=" * 70)
    print("Task 1A: Clean install migration (base -> head)")
    print("=" * 70)

    tmpdir = tempfile.mkdtemp(prefix="orquanta_migration_test_")
    db_path = os.path.join(tmpdir, "test_clean.db")
    db_url = f"sqlite:///{db_path}"

    try:
        cfg = _make_cfg(db_url)

        # Upgrade from base to head
        command.upgrade(cfg, "head")

        # Verify alembic version
        conn = sqlite3.connect(db_path)
        version = _get_alembic_version(conn)
        assert version == _script_head(), f"Expected head version, got {version}"
        print(f"  [PASS] Alembic version at head: {version}")

        # Verify all tables exist
        tables = _get_all_tables(conn)
        for t in EXPECTED_TABLES:
            assert t in tables, f"Missing table: {t}"
        print(f"  [PASS] All {len(EXPECTED_TABLES)} expected tables present")

        # Verify jobs table columns
        cols = _get_columns(conn, "jobs")
        for c in EXPECTED_JOBS_COLUMNS:
            assert c in cols, f"Missing jobs column: {c}"
        print(f"  [PASS] All {len(EXPECTED_JOBS_COLUMNS)} expected jobs columns present")

        # Verify indexes exist
        indexes = _get_indexes(conn)
        for idx in EXPECTED_INDEXES:
            assert idx in indexes, f"Missing index: {idx}"
        print(f"  [PASS] All {len(EXPECTED_INDEXES)} expected indexes present")

        # Verify job_events table structure
        je_cols = _get_columns(conn, "job_events")
        assert "id" in je_cols and "job_id" in je_cols and "event_type" in je_cols
        assert "payload" in je_cols and "agent" in je_cols
        print("  [PASS] job_events table structure correct")

        # Verify outbox_events table structure
        oe_cols = _get_columns(conn, "outbox_events")
        assert "id" in oe_cols and "aggregate_type" in oe_cols
        assert "aggregate_id" in oe_cols and "event_type" in oe_cols
        assert "payload" in oe_cols and "published" in oe_cols
        assert "published_at" in oe_cols
        print("  [PASS] outbox_events table structure correct")

        # Verify webhooks table structure (migration 008)
        wh_cols = _get_columns(conn, "webhooks")
        assert "id" in wh_cols and "user_id" in wh_cols and "url" in wh_cols
        assert "events" in wh_cols and "inbound_token" in wh_cols
        print("  [PASS] webhooks table structure correct")

        # Verify webhook_deliveries table structure (migration 008)
        wd_cols = _get_columns(conn, "webhook_deliveries")
        assert "id" in wd_cols and "webhook_id" in wd_cols
        assert "event" in wd_cols and "attempted_at" in wd_cols
        print("  [PASS] webhook_deliveries table structure correct")

        # Verify schedules table structure (migration 008)
        sch_cols = _get_columns(conn, "schedules")
        assert "id" in sch_cols and "user_id" in sch_cols and "goal" in sch_cols
        assert "cron_expr" in sch_cols and "enabled" in sch_cols
        print("  [PASS] schedules table structure correct")

        # Verify schedule_runs table structure (migration 008)
        sr_cols = _get_columns(conn, "schedule_runs")
        assert "run_id" in sr_cols and "schedule_id" in sr_cols
        assert "job_id" in sr_cols and "fired_at" in sr_cols
        print("  [PASS] schedule_runs table structure correct")

        # Verify wizard_sessions table structure (migration 009)
        ws_cols = _get_columns(conn, "wizard_sessions")
        assert "session_id" in ws_cols and "user_id" in ws_cols
        assert "step" in ws_cols and "status" in ws_cols
        print("  [PASS] wizard_sessions table structure correct")

        # Verify billing_subscriptions table structure (migration 010)
        bs_cols = _get_columns(conn, "billing_subscriptions")
        assert "org_id" in bs_cols and "stripe_customer_id" in bs_cols
        assert "plan" in bs_cols and "status" in bs_cols
        print("  [PASS] billing_subscriptions table structure correct")

        # Verify stripe_webhook_events table structure (migration 010)
        swe_cols = _get_columns(conn, "stripe_webhook_events")
        assert "event_id" in swe_cols and "event_type" in swe_cols
        assert "org_id" in swe_cols and "processed_at" in swe_cols
        print("  [PASS] stripe_webhook_events table structure correct")

        # Verify free_notebooks table structure (migration 010)
        fn_cols = _get_columns(conn, "free_notebooks")
        assert "job_id" in fn_cols and "user_id" in fn_cols
        assert "goal" in fn_cols and "notebook_json" in fn_cols
        print("  [PASS] free_notebooks table structure correct")

        # Verify idempotency is enforced per-tenant via composite unique index
        # (migration 013 replaced the single-column ix_jobs_idempotency_key).
        cur = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='ix_jobs_org_idem'"
        )
        idx_row = cur.fetchone()
        assert idx_row is not None, "composite idempotency index ix_jobs_org_idem missing"
        assert "UNIQUE" in idx_row[0].upper(), "composite idempotency index should be UNIQUE"
        print("  [PASS] per-tenant (organization_id, idempotency_key) unique index confirmed")

        # Verify foreign keys exist on jobs
        cur = conn.execute("PRAGMA foreign_key_list(jobs)")
        fks = cur.fetchall()
        fk_tables = {fk[2] for fk in fks}
        assert "organizations" in fk_tables, "Missing FK to organizations"
        assert "users" in fk_tables, "Missing FK to users"
        assert "goals" in fk_tables, "Missing FK to goals"
        assert "instances" in fk_tables, "Missing FK to instances"
        print(f"  [PASS] Jobs table foreign keys: {sorted(fk_tables)}")

        # Test that job_db code can operate against the migrated schema
        conn.execute(
            "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at) "
            "VALUES ('test-job-1', 'org-1', 'user-1', 'test intent', 'H100', 1, 'queued', 0.5, 0, '{}', '[]', datetime('now'))"
        )
        conn.commit()
        cur = conn.execute("SELECT id, status FROM jobs WHERE id = 'test-job-1'")
        row = cur.fetchone()
        assert row is not None and row[1] == "queued"
        print("  [PASS] job_db write/read against migrated schema confirmed")

        # Test idempotency_key constraint
        try:
            conn.execute(
                "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at, idempotency_key) "
                "VALUES ('test-job-2', 'org-1', 'user-1', 'test intent 2', 'H100', 1, 'queued', 0.5, 0, '{}', '[]', datetime('now'), 'idem-key-1')"
            )
            conn.execute(
                "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at, idempotency_key) "
                "VALUES ('test-job-3', 'org-1', 'user-1', 'test intent 3', 'H100', 1, 'queued', 0.5, 0, '{}', '[]', datetime('now'), 'idem-key-1')"
            )
            conn.commit()
            assert False, "Should have raised IntegrityError for duplicate idempotency_key"
        except sqlite3.IntegrityError:
            print("  [PASS] idempotency_key unique constraint enforced within an org")

        # Per-tenant: a DIFFERENT org may reuse the same idempotency_key.
        conn.execute(
            "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at, idempotency_key) "
            "VALUES ('test-job-4', 'org-2', 'user-2', 'other org same key', 'H100', 1, 'queued', 0.5, 0, '{}', '[]', datetime('now'), 'idem-key-1')"
        )
        conn.commit()
        print("  [PASS] same idempotency_key allowed across different orgs (per-tenant)")

        conn.close()
        print("\n  Task 1A: ALL CHECKS PASSED\n")

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_existing_db_upgrade():
    """Task 1B: Create DB at migration 001, upgrade to 002, verify data preserved."""
    print("=" * 70)
    print("Task 1B: Existing database upgrade (001 -> 002)")
    print("=" * 70)

    tmpdir = tempfile.mkdtemp(prefix="orquanta_upgrade_test_")
    db_path = os.path.join(tmpdir, "test_upgrade.db")
    db_url = f"sqlite:///{db_path}"

    try:
        # Step 1: Upgrade to 001 only
        cfg = _make_cfg(db_url)
        command.upgrade(cfg, "60e61bb5066b")

        conn = sqlite3.connect(db_path)

        # Verify at 001
        version = _get_alembic_version(conn)
        assert version == "60e61bb5066b", f"Expected 001 version, got {version}"
        print(f"  [PASS] Alembic version at 001: {version}")

        # Insert test data at 001 schema
        conn.execute(
            "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at) "
            "VALUES ('preserve-job-1', 'org-1', 'user-1', 'preserve me', 'H100', 1, 'running', 0.5, 10.50, '{}', '[]', datetime('now'))"
        )
        conn.execute(
            "INSERT INTO organizations (id, name, slug, plan, is_active, created_at, updated_at) "
            "VALUES ('org-1', 'Test Org', 'test-org', 'starter', 1, datetime('now'), datetime('now'))"
        )
        conn.commit()
        print("  [PASS] Test data inserted at 001 schema")

        # Verify tables at 001 (job_events and outbox_events should NOT exist yet)
        tables_001 = _get_all_tables(conn)
        assert "job_events" not in tables_001, "job_events should not exist at 001"
        assert "outbox_events" not in tables_001, "outbox_events should not exist at 001"
        print("  [PASS] job_events/outbox_events absent at 001 (expected)")

        # Verify jobs columns at 001 (002 columns should NOT exist yet)
        cols_001 = _get_columns(conn, "jobs")
        assert "script" not in cols_001, "script column should not exist at 001"
        assert "retry_count" not in cols_001, "retry_count column should not exist at 001"
        print("  [PASS] 002 columns absent at 001 (expected)")

        conn.close()

        # Step 2: Upgrade to head (002)
        command.upgrade(cfg, "head")

        conn = sqlite3.connect(db_path)

        # Verify version advanced
        version = _get_alembic_version(conn)
        assert version == _script_head(), f"Expected head version after upgrade, got {version}"
        print(f"  [PASS] Alembic version after upgrade: {version}")

        # Verify existing data preserved
        cur = conn.execute("SELECT intent FROM jobs WHERE id = 'preserve-job-1'")
        row = cur.fetchone()
        assert row is not None and row[0] == "preserve me", "Existing job data not preserved!"
        print("  [PASS] Existing job data preserved through upgrade")

        cur = conn.execute("SELECT name FROM organizations WHERE id = 'org-1'")
        row = cur.fetchone()
        assert row is not None and row[0] == "Test Org", "Existing org data not preserved!"
        print("  [PASS] Existing org data preserved through upgrade")

        # Verify 002 additions now exist
        tables_002 = _get_all_tables(conn)
        assert "job_events" in tables_002, "job_events should exist after 002"
        assert "outbox_events" in tables_002, "outbox_events should exist after 002"
        print("  [PASS] job_events and outbox_events created by 002")

        # Verify migrations 003-010 additions now exist
        assert "webhooks" in tables_002, "webhooks should exist after 008"
        assert "webhook_deliveries" in tables_002, "webhook_deliveries should exist after 008"
        assert "schedules" in tables_002, "schedules should exist after 008"
        assert "schedule_runs" in tables_002, "schedule_runs should exist after 008"
        assert "wizard_sessions" in tables_002, "wizard_sessions should exist after 009"
        assert "billing_subscriptions" in tables_002, "billing_subscriptions should exist after 010"
        assert "stripe_webhook_events" in tables_002, "stripe_webhook_events should exist after 010"
        assert "free_notebooks" in tables_002, "free_notebooks should exist after 010"
        print("  [PASS] Migrations 003-010 tables created")

        cols_002 = _get_columns(conn, "jobs")
        assert "script" in cols_002, "script column should exist after 002"
        assert "retry_count" in cols_002, "retry_count column should exist after 002"
        assert "idempotency_key" in cols_002, "idempotency_key column should exist after 002"
        print("  [PASS] 002 columns added to jobs table")

        # Verify indexes created by 002
        indexes = _get_indexes(conn)
        assert "ix_jobs_org_idem" in indexes
        assert "ix_jobs_celery_task_id" in indexes
        assert "ix_jobs_provider_job_id" in indexes
        print("  [PASS] 002 indexes created")

        # Verify new data can be inserted with 002 schema
        conn.execute(
            "INSERT INTO jobs (id, organization_id, user_id, intent, gpu_type, gpu_count, status, priority_score, cost_incurred_usd, metadata, artifacts, created_at, script, idempotency_key, retry_count) "
            "VALUES ('new-job-002', 'org-1', 'user-1', 'new job', 'A100', 2, 'queued', 0.8, 0, '{}', '[]', datetime('now'), '#!/bin/bash\necho hello', 'idem-new-1', 0)"
        )
        conn.commit()
        cur = conn.execute("SELECT script, idempotency_key, retry_count FROM jobs WHERE id = 'new-job-002'")
        row = cur.fetchone()
        assert row is not None and row[0] == "#!/bin/bash\necho hello"
        assert row[1] == "idem-new-1"
        assert row[2] == 0
        print("  [PASS] New data insertable with 002 schema columns")

        conn.close()
        print("\n  Task 1B: ALL CHECKS PASSED\n")

    except Exception as exc:
        print(f"\n  Task 1B FAILED: {exc}\n")
        import traceback
        traceback.print_exc()
        raise
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    print("=" * 70)
    print("TASK 1: MIGRATION VERIFICATION")
    print("=" * 70)
    try:
        test_clean_install()
        print("\n  [PASS] Task 1A: Clean install\n")
    except Exception as exc:
        print(f"\n  [FAIL] Task 1A: {exc}\n")

    try:
        test_existing_db_upgrade()
        print("\n  [PASS] Task 1B: Existing DB upgrade\n")
    except Exception as exc:
        print(f"\n  [FAIL] Task 1B: {exc}\n")
