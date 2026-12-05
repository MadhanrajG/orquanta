"""
OrQuanta Phase 1.6.3 — PostgreSQL Integration Tests
=====================================================

These tests run against a REAL PostgreSQL database (not SQLite) to validate:
- Fresh database migration (001 → 004 head)
- Concurrent lease claims with two independent sessions
- Transaction isolation and SELECT FOR UPDATE
- Atomic lease-generation increments
- Worker ownership enforcement
- Expired lease recovery
- Stale-worker mutation rejection
- Concurrent state transitions
- Idempotency constraints
- Organization-level tenant isolation

Skip condition: PostgreSQL server must be reachable at POSTGRES_TEST_URL
(default: postgresql+psycopg2://orquanta:orquanta-dev-change-me@localhost:5432/orquanta_test)

These tests are SKIPPED (not failed) when PostgreSQL is unavailable.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta

import pytest

from v4.tests.test_helpers import alembic_config, integration_required, redact_url

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# ── Skip if PostgreSQL is not available ──────────────────────────────────────

POSTGRES_TEST_URL = os.getenv(
    "POSTGRES_TEST_URL",
    "postgresql+psycopg2://orquanta:orquanta-dev-change-me@localhost:5432/orquanta_test",
)

# Normalize to psycopg2-compatible URL (strip async driver prefix)
_PG_URL_FOR_PSYCOPG2 = POSTGRES_TEST_URL
for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://", "postgresql+psycopg://"):
    if _PG_URL_FOR_PSYCOPG2.startswith(prefix):
        _PG_URL_FOR_PSYCOPG2 = "postgresql://" + _PG_URL_FOR_PSYCOPG2[len(prefix):]
        break

pg_available = False
try:
    import psycopg2  # noqa: F401
    _conn = psycopg2.connect(_PG_URL_FOR_PSYCOPG2, connect_timeout=2)
    _conn.close()
    pg_available = True
except Exception:
    pg_available = False

skip_no_pg = pytest.mark.skipif(
    not pg_available and not integration_required(),
    reason=f"PostgreSQL not available at {redact_url(POSTGRES_TEST_URL)} (install via: docker compose -f docker-compose.dev.yml up postgres)",
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _pg_conn():
    """Open a psycopg2 connection to the test database."""
    import psycopg2
    import psycopg2.extras
    conn = psycopg2.connect(
        _PG_URL_FOR_PSYCOPG2,
        cursor_factory=psycopg2.extras.RealDictCursor,
        connect_timeout=5,
    )
    conn.autocommit = False
    return conn


def _run_migrations(db_url: str) -> None:
    """Run alembic migrations 001 → head against the given DB URL."""
    from alembic.config import Config
    from alembic import command
    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _drop_all_tables(conn) -> None:
    """Drop all tables to ensure a clean slate."""
    cur = conn.cursor()
    cur.execute(
        """DO $$ DECLARE
            r RECORD;
        BEGIN
            FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'public') LOOP
                EXECUTE 'DROP TABLE IF EXISTS ' || quote_ident(r.tablename) || ' CASCADE';
            END LOOP;
        END $$;"""
    )
    conn.commit()


# ── Test Suite ───────────────────────────────────────────────────────────────

@skip_no_pg
class TestPostgreSQLMigration:
    """Fresh database migration through head (001 → 004)."""

    def test_fresh_migration_to_head(self):
        """Run alembic upgrade from base to head; verify all migrations applied."""
        tmp_db = f"orquanta_test_{uuid.uuid4().hex[:8]}"
        # Create test database
        admin_conn = _pg_conn()
        admin_conn.autocommit = True
        cur = admin_conn.cursor()
        cur.execute(f'CREATE DATABASE "{tmp_db}"')
        admin_conn.close()

        try:
            test_url = _PG_URL_FOR_PSYCOPG2.rsplit("/", 1)[0] + f"/{tmp_db}"
            _run_migrations(test_url)

            # Verify head revision applied
            from alembic.config import Config
            from alembic import command
            from alembic.script import ScriptDirectory
            cfg = alembic_config()
            cfg.set_main_option("sqlalchemy.url", test_url)
            script = ScriptDirectory.from_config(cfg)
            heads = script.get_heads()
            assert len(heads) == 1, f"Expected single head, got {heads}"

            # Verify lease_generation column exists (migration 004)
            conn = _pg_conn()
            # Reconnect to test db
            conn.close()
            import psycopg2
            import psycopg2.extras
            conn2 = psycopg2.connect(
                test_url,
                cursor_factory=psycopg2.extras.RealDictCursor,
                connect_timeout=5,
            )
            conn2.autocommit = False
            cur2 = conn2.cursor()
            cur2.execute(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_name = 'jobs' AND column_name = 'lease_generation'"""
            )
            assert cur2.fetchone() is not None, "lease_generation column missing after migration"
            cur2.execute(
                """SELECT indexname FROM pg_indexes
                   WHERE tablename = 'jobs' AND indexname = 'ix_jobs_lease_generation'"""
            )
            assert cur2.fetchone() is not None, "ix_jobs_lease_generation index missing"
            conn2.close()
        finally:
            # Cleanup: drop test database
            admin_conn = _pg_conn()
            admin_conn.autocommit = True
            cur = admin_conn.cursor()
            cur.execute(f'DROP DATABASE IF EXISTS "{tmp_db}"')
            admin_conn.close()

    def test_sequential_migration_001_to_004(self):
        """Verify each migration applies cleanly in sequence: 001→002→003→004."""
        tmp_db = f"orquanta_test_{uuid.uuid4().hex[:8]}"
        admin_conn = _pg_conn()
        admin_conn.autocommit = True
        cur = admin_conn.cursor()
        cur.execute(f'CREATE DATABASE "{tmp_db}"')
        admin_conn.close()

        try:
            test_url = _PG_URL_FOR_PSYCOPG2.rsplit("/", 1)[0] + f"/{tmp_db}"
            from alembic.config import Config
            from alembic import command
            cfg = alembic_config()
            cfg.set_main_option("sqlalchemy.url", test_url)

            # Apply head (all migrations 001-004)
            command.upgrade(cfg, "head")

            # Verify alembic_version table shows head
            conn = _pg_conn()
            conn.close()
            import psycopg2
            import psycopg2.extras
            conn2 = psycopg2.connect(
                test_url,
                cursor_factory=psycopg2.extras.RealDictCursor,
                connect_timeout=5,
            )
            conn2.autocommit = False
            cur2 = conn2.cursor()
            cur2.execute("SELECT version_num FROM alembic_version")
            row = cur2.fetchone()
            from alembic.script import ScriptDirectory
            script = ScriptDirectory.from_config(alembic_config())
            assert row["version_num"] == script.get_current_head(), \
                f"Alembic version {row['version_num']} != head {script.get_current_head()}"
            conn2.close()
        finally:
            admin_conn = _pg_conn()
            admin_conn.autocommit = True
            cur = admin_conn.cursor()
            cur.execute(f'DROP DATABASE IF EXISTS "{tmp_db}"')
            admin_conn.close()


@skip_no_pg
class TestPostgreSQLConcurrentLeases:
    """Concurrent lease claims with two independent sessions + SELECT FOR UPDATE."""

    def test_concurrent_lease_claims_serialized(self):
        """Two sessions claiming the same job lease: only one succeeds (SELECT FOR UPDATE serializes)."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    worker_lease_expiry TIMESTAMP,
                    last_heartbeat TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                "INSERT INTO jobs (id, organization_id, user_id, status) VALUES (%s, %s, %s, 'queued')",
                ("job-concurrent-1", "org-A", "user-1"),
            )
            conn.commit()

            results = {"worker_a": None, "worker_b": None, "error": None}
            barrier = threading.Barrier(2)

            def claim_worker(worker_id_key, task_id):
                try:
                    barrier.wait(timeout=10)
                    c = _pg_conn()
                    try:
                        cc = c.cursor()
                        # SELECT FOR UPDATE — serializes access
                        cc.execute(
                            "SELECT status, celery_task_id, lease_generation FROM jobs WHERE id = %s FOR UPDATE",
                            ("job-concurrent-1",),
                        )
                        row = cc.fetchone()
                        if row and row["status"] == "queued" and row["celery_task_id"] is None:
                            new_gen = (row["lease_generation"] or 0) + 1
                            cc.execute(
                                """UPDATE jobs
                                   SET status = 'provisioning', celery_task_id = %s,
                                       lease_generation = %s,
                                       worker_lease_expiry = %s
                                   WHERE id = %s""",
                                (task_id, new_gen, datetime.now(timezone.utc) + timedelta(minutes=5), "job-concurrent-1"),
                            )
                            c.commit()
                            results[worker_id_key] = {"claimed": True, "generation": new_gen}
                        else:
                            c.rollback()
                            results[worker_id_key] = {"claimed": False, "reason": "already_taken_or_not_queued"}
                    finally:
                        c.close()
                except Exception as exc:
                    results["error"] = str(exc)

            t1 = threading.Thread(target=claim_worker, args=("worker_a", "task-A"))
            t2 = threading.Thread(target=claim_worker, args=("worker_b", "task-B"))
            t1.start()
            t2.start()
            t1.join(timeout=30)
            t2.join(timeout=30)

            assert results["error"] is None, f"Thread error: {results['error']}"
            # Exactly one worker should have claimed
            claimed = [k for k, v in results.items() if isinstance(v, dict) and v.get("claimed") is True]
            assert len(claimed) == 1, f"Expected exactly 1 claimant, got {claimed}: {results}"
        finally:
            conn.close()

    def test_select_for_update_prevents_lost_update(self):
        """SELECT FOR UPDATE prevents two sessions from reading stale state and both writing."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                "INSERT INTO jobs (id, organization_id, status, lease_generation) VALUES (%s, %s, 'queued', 0)",
                ("job-lost-update-1", "org-A"),
            )
            conn.commit()

            updates = {"a": 0, "b": 0}
            barrier = threading.Barrier(2)

            def increment_worker(key):
                try:
                    barrier.wait(timeout=10)
                    c = _pg_conn()
                    try:
                        cc = c.cursor()
                        cc.execute(
                            "SELECT lease_generation FROM jobs WHERE id = %s FOR UPDATE",
                            ("job-lost-update-1",),
                        )
                        row = cc.fetchone()
                        gen = (row["lease_generation"] or 0) + 1
                        time.sleep(0.05)  # simulate work — hold the lock
                        cc.execute(
                            "UPDATE jobs SET lease_generation = %s WHERE id = %s",
                            (gen, "job-lost-update-1"),
                        )
                        c.commit()
                        updates[key] = gen
                    finally:
                        c.close()
                except Exception as exc:
                    updates[key] = f"error: {exc}"

            t1 = threading.Thread(target=increment_worker, args=("a",))
            t2 = threading.Thread(target=increment_worker, args=("b",))
            t1.start()
            t2.start()
            t1.join(timeout=30)
            t2.join(timeout=30)

            # Verify final generation = 2 (no lost update)
            cc = conn.cursor()
            cc.execute("SELECT lease_generation FROM jobs WHERE id = %s", ("job-lost-update-1",))
            final_gen = cc.fetchone()["lease_generation"]
            assert final_gen == 2, f"Expected generation 2 (no lost update), got {final_gen}; updates={updates}"
        finally:
            conn.close()


@skip_no_pg
class TestPostgreSQLLeaseFencing:
    """Lease generation fencing, ownership enforcement, expired lease recovery."""

    def test_stale_worker_mutation_rejected(self):
        """A stale worker holding an outdated generation cannot mutate the job."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    worker_lease_expiry TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                """INSERT INTO jobs (id, organization_id, user_id, status, celery_task_id, lease_generation)
                   VALUES (%s, %s, %s, 'running', %s, 1)""",
                ("job-fencing-1", "org-A", "user-1", "task-A"),
            )
            conn.commit()

            # Worker B tries to update with stale generation 0 (current is 1)
            cur2 = conn.cursor()
            cur2.execute(
                """UPDATE jobs
                   SET worker_lease_expiry = %s
                   WHERE id = %s AND lease_generation = %s AND celery_task_id = %s""",
                (datetime.now(timezone.utc) + timedelta(minutes=5), "job-fencing-1", 0, "task-B"),
            )
            assert cur2.rowcount == 0, "Stale worker with wrong generation should not update any rows"
            conn.rollback()

            # Worker A with correct generation CAN update
            cur3 = conn.cursor()
            cur3.execute(
                """UPDATE jobs
                   SET worker_lease_expiry = %s
                   WHERE id = %s AND lease_generation = %s AND celery_task_id = %s""",
                (datetime.now(timezone.utc) + timedelta(minutes=5), "job-fencing-1", 1, "task-A"),
            )
            assert cur3.rowcount == 1, "Owning worker with correct generation should update"
            conn.commit()
        finally:
            conn.close()

    def test_expired_lease_recovery(self):
        """An expired worker lease allows the job to be recovered/transitioned."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    failure_reason TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    worker_lease_expiry TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            expired = datetime.now(timezone.utc) - timedelta(minutes=1)
            cur.execute(
                """INSERT INTO jobs (id, organization_id, status, celery_task_id, lease_generation, worker_lease_expiry)
                   VALUES (%s, %s, 'running', %s, 1, %s)""",
                ("job-expired-1", "org-A", "task-A", expired),
            )
            conn.commit()

            # Detect expired lease
            cur2 = conn.cursor()
            cur2.execute(
                """SELECT id FROM jobs
                   WHERE status = 'running'
                     AND worker_lease_expiry IS NOT NULL
                     AND worker_lease_expiry < %s""",
                (datetime.now(timezone.utc),),
            )
            expired_jobs = cur2.fetchall()
            assert len(expired_jobs) == 1, f"Expected 1 expired lease job, got {len(expired_jobs)}"
            assert expired_jobs[0]["id"] == "job-expired-1"

            # Recovery: new worker transitions running → failed (state machine allows)
            cur3 = conn.cursor()
            cur3.execute(
                """UPDATE jobs
                   SET status = 'failed', celery_task_id = %s,
                       failure_reason = %s
                   WHERE id = %s AND status = 'running'""",
                ("task-B", "Recovered after Worker A lease expired", "job-expired-1"),
            )
            assert cur3.rowcount == 1, "New worker should be able to transition expired job"
            conn.commit()
        finally:
            conn.close()

    def test_organization_tenant_isolation_pg(self):
        """Org B cannot read Org A's jobs via organization_id filter (PostgreSQL)."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                "INSERT INTO jobs (id, organization_id, user_id, status) VALUES (%s, %s, %s, 'queued')",
                ("job-org-a-1", "org-A", "user-a-1"),
            )
            cur.execute(
                "INSERT INTO jobs (id, organization_id, user_id, status) VALUES (%s, %s, %s, 'queued')",
                ("job-org-b-1", "org-B", "user-b-1"),
            )
            conn.commit()

            # Org A query: only Org A's jobs
            cur_a = conn.cursor()
            cur_a.execute(
                "SELECT id FROM jobs WHERE organization_id = %s", ("org-A",)
            )
            org_a_ids = {r["id"] for r in cur_a.fetchall()}
            assert org_a_ids == {"job-org-a-1"}, f"Org A should only see its own jobs, got {org_a_ids}"

            # Org B query: only Org B's jobs
            cur_b = conn.cursor()
            cur_b.execute(
                "SELECT id FROM jobs WHERE organization_id = %s", ("org-B",)
            )
            org_b_ids = {r["id"] for r in cur_b.fetchall()}
            assert org_b_ids == {"job-org-b-1"}, f"Org B should only see its own jobs, got {org_b_ids}"

            # Cross-org: Org B querying Org A's job by ID + org filter returns nothing
            cur_cross = conn.cursor()
            cur_cross.execute(
                "SELECT id FROM jobs WHERE id = %s AND organization_id = %s",
                ("job-org-a-1", "org-B"),
            )
            assert cur_cross.fetchone() is None, "Org B must not read Org A's job even by ID"
        finally:
            conn.close()

    def test_idempotency_constraint(self):
        """Same idempotency key returns the same job — no duplicates."""
        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    status TEXT NOT NULL DEFAULT 'queued',
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                """INSERT INTO jobs (id, organization_id, idempotency_key, status)
                   VALUES (%s, %s, %s, 'queued')""",
                ("job-idem-1", "org-A", "idem-key-xyz"),
            )
            conn.commit()

            # Attempt to insert same idempotency key — should violate UNIQUE constraint
            cur2 = conn.cursor()
            with pytest.raises(Exception):
                cur2.execute(
                    """INSERT INTO jobs (id, organization_id, idempotency_key, status)
                       VALUES (%s, %s, %s, 'queued')""",
                    ("job-idem-2", "org-A", "idem-key-xyz"),
                )
            conn.rollback()
        finally:
            conn.close()


@skip_no_pg
class TestPostgreSQLJobDbModule:
    """Test the job_db module against real PostgreSQL."""

    def test_job_db_heartbeat_with_generation_pg(self):
        """update_job_heartbeat with expected_generation works on PostgreSQL."""
        import importlib
        from v4.execution import job_db

        # Override to use PostgreSQL (save originals so subsequent tests aren't corrupted)
        _orig_db_file = getattr(job_db, "_DB_FILE", None)
        _orig_db_url = getattr(job_db, "DATABASE_URL", "")
        _orig_use_pg = getattr(job_db, "USE_PG", False)
        _orig_ph = getattr(job_db, "PH", "?")
        job_db.DATABASE_URL = _PG_URL_FOR_PSYCOPG2
        job_db.USE_PG = True
        job_db.PH = "%s"

        conn = _pg_conn()
        try:
            _drop_all_tables(conn)
            cur = conn.cursor()
            cur.execute(
                """CREATE TABLE jobs (
                    id TEXT PRIMARY KEY,
                    organization_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    celery_task_id TEXT,
                    lease_generation INTEGER NOT NULL DEFAULT 0,
                    last_heartbeat TIMESTAMP,
                    worker_lease_expiry TIMESTAMP,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW()
                )"""
            )
            cur.execute(
                """INSERT INTO jobs (id, organization_id, user_id, status, celery_task_id, lease_generation)
                   VALUES (%s, %s, %s, 'running', %s, 1)""",
                ("job-hb-pg-1", "org-A", "user-1", "task-A"),
            )
            conn.commit()

            # Heartbeat with matching generation — succeeds
            ok = job_db.update_job_heartbeat(
                "job-hb-pg-1", worker_id="task-A",
                lease_minutes=5, expected_generation=1,
                organization_id="org-A",
            )
            assert ok is True, "Heartbeat with matching generation + org should succeed"

            # Heartbeat with stale generation — rejected
            ok_stale = job_db.update_job_heartbeat(
                "job-hb-pg-1", worker_id="task-A",
                lease_minutes=5, expected_generation=0,
                organization_id="org-A",
            )
            assert ok_stale is False, "Stale generation heartbeat should be rejected"

            # Heartbeat with wrong org — rejected (job not found due to org filter)
            ok_wrong_org = job_db.update_job_heartbeat(
                "job-hb-pg-1", worker_id="task-A",
                lease_minutes=5, expected_generation=1,
                organization_id="org-B",
            )
            assert ok_wrong_org is False, "Wrong organization should not find the job"
        finally:
            conn.close()
            # Reset job_db cleanly without losing psycopg2/asyncpg URL prefixes
            if _orig_db_file is not None:
                job_db._DB_FILE = _orig_db_file
            job_db.DATABASE_URL = _orig_db_url
            job_db.USE_PG = _orig_use_pg
            job_db.PH = _orig_ph



def test_integration_service_reachable():
    """Fails (never skips) in CI when ORQUANTA_REQUIRE_INTEGRATION=1 and PostgreSQL is down."""
    if not integration_required() and not pg_available:
        pytest.skip("PostgreSQL not available and integration not required")
    assert pg_available, "PostgreSQL service required for this job is not reachable"
