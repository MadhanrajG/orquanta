"""Reliability: alembic migration chain round-trip regression.

Guards against a broken migration chain or a non-reversible latest migration:
  * Fresh base -> head lands on the expected head revision with key tables.
  * The latest migration round-trips (head -> prev -> head) cleanly.
  * No duplicate/branch heads (single linear head).
"""
from __future__ import annotations

import os
import shutil
import tempfile

import sqlalchemy as sa
from alembic import command
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from v4.tests.test_helpers import alembic_config

EXPECTED_HEAD = "013_job_idem_composite"
PREV = "012_deployment_org"


def _cfg(db_url: str):
    return alembic_config(db_url)


def _version(db_path: str):
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    rev = MigrationContext.configure(conn).get_current_revision()
    conn.close()
    engine.dispose()
    return rev


def _tables(db_path: str) -> set:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    names = set(sa.inspect(conn).get_table_names())
    conn.close()
    engine.dispose()
    return names


def _columns(db_path: str, table: str) -> set:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    cols = {c["name"] for c in sa.inspect(conn).get_columns(table)}
    conn.close()
    engine.dispose()
    return cols


def _indexes(db_path: str, table: str) -> set:
    engine = sa.create_engine(f"sqlite:///{db_path}")
    conn = engine.connect()
    idx = {ix["name"] for ix in sa.inspect(conn).get_indexes(table)}
    conn.close()
    engine.dispose()
    return idx


def test_single_linear_head():
    cfg = _cfg("sqlite://")
    script = ScriptDirectory.from_config(cfg)
    heads = list(script.get_heads())
    assert heads == [EXPECTED_HEAD], f"expected single head {EXPECTED_HEAD}, got {heads}"


def test_fresh_upgrade_reaches_head_with_key_tables():
    tmpdir = tempfile.mkdtemp(prefix="mig_fresh_")
    db_path = os.path.join(tmpdir, "test.db")
    try:
        cfg = _cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "head")
        assert _version(db_path) == EXPECTED_HEAD

        tables = _tables(db_path)
        # Spot-check tables from several migrations across the chain.
        for t in ("users", "organizations", "jobs", "support_tickets"):
            assert t in tables, f"missing table {t} after upgrade to head"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_latest_migration_round_trips():
    tmpdir = tempfile.mkdtemp(prefix="mig_round_")
    db_path = os.path.join(tmpdir, "test.db")
    try:
        cfg = _cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "head")
        # 013 swaps the global unique index for a composite (org, idem) one.
        assert "ix_jobs_org_idem" in _indexes(db_path, "jobs")
        assert "ix_jobs_idempotency_key" not in _indexes(db_path, "jobs")

        command.downgrade(cfg, PREV)
        assert _version(db_path) == PREV
        assert "ix_jobs_idempotency_key" in _indexes(db_path, "jobs")
        assert "ix_jobs_org_idem" not in _indexes(db_path, "jobs")

        command.upgrade(cfg, "head")
        assert _version(db_path) == EXPECTED_HEAD
        assert "ix_jobs_org_idem" in _indexes(db_path, "jobs")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def test_upgrade_is_idempotent():
    tmpdir = tempfile.mkdtemp(prefix="mig_idem_")
    db_path = os.path.join(tmpdir, "test.db")
    try:
        cfg = _cfg(f"sqlite:///{db_path}")
        command.upgrade(cfg, "head")
        tables_1 = _tables(db_path)
        command.upgrade(cfg, "head")  # no-op
        assert _version(db_path) == EXPECTED_HEAD
        assert _tables(db_path) == tables_1, "repeated upgrade must not change the schema"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)