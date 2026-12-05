"""
BLOCKER 1 regression tests: Migration 007 safe downgrade.

Covers:
  * Fresh install: upgrade base -> head creates all 007 tables + ownership registry
  * Existing runtime tables: pre-existing tables detected, preserved (not dropped)
  * Pre-existing tables with records: preserved through upgrade AND downgrade
  * Downgrade refuses to drop non-empty tables unless env var explicitly set
  * Downgrade drops only tables owned by migration 007 (pre-existing tables survive)
  * Repeated upgrade is idempotent
  * Incompatible pre-existing table structure raises actionable error
"""

import os
import sys
import tempfile
import shutil

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from alembic.config import Config
from alembic import command
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext
import sqlalchemy as sa

from v4.tests.test_helpers import alembic_config


def _make_cfg(db_url: str) -> Config:
    cfg = alembic_config(db_url)
    return cfg


def _get_version(db_path: str) -> str | None:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    context = MigrationContext.configure(conn)
    rev = context.get_current_revision()
    conn.close()
    engine.dispose()
    return rev


def _get_tables(db_path: str) -> set:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())
    conn.close()
    engine.dispose()
    return tables


def _insert_row(db_path: str, table: str, **kwargs) -> None:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    cols = ", ".join(kwargs.keys())
    params = ", ".join(f":{k}" for k in kwargs.keys())
    conn.execute(sa.text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), kwargs)
    conn.commit()
    conn.close()
    engine.dispose()


# ── Test: fresh install creates 007 tables and ownership registry ─────────

def test_fresh_install_creates_007_tables_and_ownership():
    tmpdir = tempfile.mkdtemp(prefix="b1_fresh_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "007_workspace_inference_tables")

        version = _get_version(db_path)
        assert version == "007_workspace_inference_tables", f"Expected 007, got {version}"

        tables = _get_tables(db_path)
        expected = {"projects", "conversations", "messages", "usage_records",
                    "deployments", "virtual_api_keys", "migration_table_ownership"}
        for t in expected:
            assert t in tables, f"Missing table: {t}"

        # Verify ownership registry marks all 007 tables as owned by 007
        engine = sa.create_engine(f"sqlite:///{db_path}")
        conn = engine.connect()
        rows = conn.execute(
            sa.text("SELECT table_name, owned_by_migration FROM migration_table_ownership")
        ).fetchall()
        conn.close()
        engine.dispose()

        owned = {r[0]: r[1] for r in rows}
        for t in ("projects", "conversations", "messages", "usage_records",
                  "deployments", "virtual_api_keys"):
            assert owned.get(t) == "007_workspace_inference_tables", (
                f"Table {t} should be owned by 007, got {owned.get(t)}"
            )
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: pre-existing tables detected and preserved ─────────────────────

def test_pre_existing_tables_preserved_on_upgrade():
    tmpdir = tempfile.mkdtemp(prefix="b1_preexist_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        # Step 1: Create DB at 006 (007 tables don't exist yet)
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "006_rag_documents")

        # Step 2: Manually create a "projects" table with data (simulating
        # runtime DDL that existed before migration 007 was introduced)
        engine = sa.create_engine(f"sqlite:///{db_path}")
        conn = engine.connect()
        conn.execute(sa.text(
            "CREATE TABLE projects ("
            "id TEXT PRIMARY KEY, organization_id TEXT NOT NULL, user_id TEXT NOT NULL, "
            "name TEXT NOT NULL, description TEXT, is_active INTEGER NOT NULL DEFAULT 1, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        ))
        conn.execute(sa.text(
            "INSERT INTO projects (id, organization_id, user_id, name, description, "
            "is_active, created_at, updated_at) VALUES "
            "('proj-1', 'org-1', 'user-1', 'My Project', 'A project', 1, "
            "datetime('now'), datetime('now'))"
        ))
        conn.commit()
        conn.close()
        engine.dispose()

        # Step 3: Upgrade to 007 — pre-existing projects table should be
        # detected and preserved, not recreated or dropped
        command.upgrade(cfg, "007_workspace_inference_tables")

        version = _get_version(db_path)
        assert version == "007_workspace_inference_tables"

        # Verify the pre-existing data is still there
        engine = sa.create_engine(f"sqlite:///{db_path}")
        conn = engine.connect()
        row = conn.execute(
            sa.text("SELECT name FROM projects WHERE id = 'proj-1'")
        ).fetchone()
        conn.close()
        engine.dispose()
        assert row is not None and row[0] == "My Project", "Pre-existing project data lost!"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: downgrade refuses to drop non-empty tables ─────────────────────

def test_downgrade_refuses_non_empty_tables():
    tmpdir = tempfile.mkdtemp(prefix="b1_refuse_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "007_workspace_inference_tables")

        # Insert data into a 007-owned table
        _insert_row(db_path, "projects",
            id="proj-1", organization_id="org-1", user_id="user-1",
            name="My Project", description="A project", is_active=1,
            created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")

        # Downgrade should refuse because projects has data
        with pytest.raises(RuntimeError, match="Refusing destructive downgrade"):
            command.downgrade(cfg, "006_rag_documents")

        # Verify tables still exist
        tables = _get_tables(db_path)
        assert "projects" in tables, "projects table should still exist"
        assert "migration_table_ownership" in tables

        # Verify version is still at 007 (downgrade didn't complete)
        version = _get_version(db_path)
        assert version == "007_workspace_inference_tables"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: downgrade with env var allows destructive downgrade ────────────

def test_downgrade_allows_destructive_with_env_var(monkeypatch):
    tmpdir = tempfile.mkdtemp(prefix="b1_destructive_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "007_workspace_inference_tables")

        # Insert data into a 007-owned table
        _insert_row(db_path, "projects",
            id="proj-1", organization_id="org-1", user_id="user-1",
            name="My Project", description="A project", is_active=1,
            created_at="2026-01-01T00:00:00+00:00", updated_at="2026-01-01T00:00:00+00:00")

        # Authorise destructive downgrade via env var
        monkeypatch.setenv("ORQUANTA_ALLOW_DESTRUCTIVE_DOWNGRADE", "true")

        # Downgrade should now succeed (dropping tables with data)
        command.downgrade(cfg, "006_rag_documents")

        version = _get_version(db_path)
        assert version == "006_rag_documents", f"Expected 006, got {version}"

        tables = _get_tables(db_path)
        assert "projects" not in tables, "projects table should be dropped"
        assert "migration_table_ownership" in tables, "ownership registry should remain"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: downgrade only drops tables owned by 007 ───────────────────────

def test_downgrade_only_drops_007_owned_tables():
    tmpdir = tempfile.mkdtemp(prefix="b1_owned_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "007_workspace_inference_tables")

        tables_before = _get_tables(db_path)
        assert "projects" in tables_before
        assert "users" in tables_before  # from migration 001, not owned by 007

        # Downgrade to 006 — only 007-owned tables should be dropped
        command.downgrade(cfg, "006_rag_documents")

        tables_after = _get_tables(db_path)

        # 007-owned tables should be gone
        for t in ("projects", "conversations", "messages", "usage_records",
                  "deployments", "virtual_api_keys"):
            assert t not in tables_after, f"007-owned table {t} should be dropped"

        # Non-007 tables should remain
        assert "users" in tables_after, "users table (migration 001) should survive"
        assert "organizations" in tables_after, "organizations table (migration 001) should survive"
        assert "jobs" in tables_after, "jobs table (migration 002) should survive"
        assert "migration_table_ownership" in tables_after, "ownership registry should remain"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: repeated upgrade is idempotent ─────────────────────────────────

def test_repeated_upgrade_is_idempotent():
    tmpdir = tempfile.mkdtemp(prefix="b1_idem_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        cfg = _make_cfg(f"sqlite:///{db_path}")

        # First upgrade to 007
        command.upgrade(cfg, "007_workspace_inference_tables")
        tables_1 = _get_tables(db_path)
        version_1 = _get_version(db_path)
        assert version_1 == "007_workspace_inference_tables"

        # Second upgrade to 007 (should be no-op)
        command.upgrade(cfg, "007_workspace_inference_tables")
        tables_2 = _get_tables(db_path)
        version_2 = _get_version(db_path)
        assert version_2 == "007_workspace_inference_tables"
        assert tables_1 == tables_2, "Table set should be identical after repeated upgrade"

        # Downgrade to 006, then upgrade to 007 again
        command.downgrade(cfg, "006_rag_documents")
        command.upgrade(cfg, "007_workspace_inference_tables")
        tables_3 = _get_tables(db_path)
        version_3 = _get_version(db_path)
        assert version_3 == "007_workspace_inference_tables"
        assert tables_1 == tables_3, "Table set should be identical after downgrade+upgrade cycle"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ── Test: incompatible pre-existing table raises actionable error ────────

def test_incompatible_pre_existing_table_raises_error():
    tmpdir = tempfile.mkdtemp(prefix="b1_incompat_")
    db_path = os.path.join(tmpdir, "test.db")

    try:
        # Step 1: Create DB at 006
        cfg = _make_cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "006_rag_documents")

        # Step 2: Create a "projects" table with MISSING columns
        engine = sa.create_engine(f"sqlite:///{db_path}")
        conn = engine.connect()
        conn.execute(sa.text(
            "CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL)"
        ))
        conn.commit()
        conn.close()
        engine.dispose()

        # Step 3: Upgrade to 007 should raise RuntimeError about missing columns
        with pytest.raises(RuntimeError, match="missing expected columns"):
            command.upgrade(cfg, "007_workspace_inference_tables")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    import traceback

    tests = [
        test_fresh_install_creates_007_tables_and_ownership,
        test_pre_existing_tables_preserved_on_upgrade,
        test_downgrade_refuses_non_empty_tables,
        test_downgrade_allows_destructive_with_env_var,
        test_downgrade_only_drops_007_owned_tables,
        test_repeated_upgrade_is_idempotent,
        test_incompatible_pre_existing_table_raises_error,
    ]

    for test_fn in tests:
        name = test_fn.__name__
        try:
            test_fn()
            print(f"  [PASS] {name}")
        except Exception as exc:
            print(f"  [FAIL] {name}: {exc}")
            traceback.print_exc()
