# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Deployment Record Persistence
=======================================
Durable storage for GPU deployment lifecycle records (backing
inference/vllm_adapter.py `_DEPLOYMENTS`, formerly in-memory only — audit M-002).

Persisting deployments means active GPU instances are NOT forgotten on an API
restart; the startup reconciler (P0-5) can then detect and clean up orphans
instead of leaving billable GPU instances running with no record.

Mirrors the raw-SQL psycopg2/SQLite pattern used by database/persistence.py.
"""
from __future__ import annotations

import logging
import os

from ..database.dsn import libpq_dsn as _libpq_dsn
from typing import Any, Optional

logger = logging.getLogger("orquanta.inference.deployment_store")

_DATABASE_URL = os.getenv("DATABASE_URL", "")
_USE_PG = _DATABASE_URL.startswith((
    "postgresql://",
    "postgres://",
    "postgresql+asyncpg://",
    "postgresql+psycopg2://",
    "postgresql+psycopg://",
))

if _USE_PG:
    try:
        import psycopg2
        import psycopg2.extras
    except ImportError as exc:
        raise RuntimeError(
            "DATABASE_URL is PostgreSQL but psycopg2-binary is not installed."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")

_ENSURED = False

# Columns persisted for a deployment record (matches DeploymentRecord fields).
_COLUMNS = [
    "deployment_id", "model_id", "hf_id", "engine", "quantisation",
    "gpu_model", "gpu_count", "provider", "region", "status",
    "organization_id",
    "instance_id", "inference_endpoint", "health_endpoint", "api_key_prefix",
    "hourly_rate_usd", "deploy_job_id", "failure_reason", "created_at",
    "ready_at", "is_real",
]

# Statuses considered "active" (a GPU instance may still exist / be billing).
ACTIVE_STATUSES = ("pending", "provisioning", "starting", "ready", "mock")


def _ph() -> str:
    return "%s" if _USE_PG else "?"


def _get_db():
    if _USE_PG:
        conn = psycopg2.connect(
            _libpq_dsn(_DATABASE_URL),
            cursor_factory=psycopg2.extras.RealDictCursor,
            connect_timeout=10,
        )
        conn.autocommit = False
        return conn
    import sqlite3
    conn = sqlite3.connect(_DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


_DDL = """
    CREATE TABLE IF NOT EXISTS deployments (
        deployment_id      TEXT PRIMARY KEY,
        model_id           TEXT NOT NULL DEFAULT '',
        hf_id              TEXT NOT NULL DEFAULT '',
        engine             TEXT NOT NULL DEFAULT 'vllm',
        quantisation       TEXT NOT NULL DEFAULT '',
        gpu_model          TEXT NOT NULL DEFAULT '',
        gpu_count          INTEGER NOT NULL DEFAULT 1,
        provider           TEXT NOT NULL DEFAULT '',
        region               TEXT NOT NULL DEFAULT '',
        status               TEXT NOT NULL DEFAULT 'pending',
        organization_id      TEXT NOT NULL DEFAULT '',
        instance_id        TEXT,
        inference_endpoint TEXT,
        health_endpoint    TEXT,
        api_key_prefix     TEXT,
        hourly_rate_usd    REAL,
        deploy_job_id      TEXT,
        failure_reason     TEXT,
        created_at         TEXT,
        ready_at           TEXT,
        is_real            INTEGER NOT NULL DEFAULT 0,
        updated_at         TEXT
    )
"""


def ensure_table() -> None:
    """Create the deployments table if it does not exist. Idempotent."""
    # PostgreSQL schema is owned by Alembic (migrations 001-007); runtime DDL
    # is a SQLite dev/test convenience only and must not create drifting tables.
    if _USE_PG:
        return
    global _ENSURED
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(_DDL)
            conn.commit()
            cur.close()
        else:
            conn.execute(_DDL)
            # Upgrade pre-existing SQLite deployments tables (created before
            # organization_id existed) by adding the column if absent. Legacy
            # rows get '' (unknown tenant) and are never matched by a real org.
            cols = {r[1] for r in conn.execute("PRAGMA table_info(deployments)").fetchall()}
            if "organization_id" not in cols:
                conn.execute(
                    "ALTER TABLE deployments ADD COLUMN organization_id TEXT NOT NULL DEFAULT ''"
                )
            conn.commit()
        conn.close()
        _ENSURED = True
    except Exception as exc:
        logger.warning(f"[deployment_store] ensure_table failed (non-fatal): {exc}")


def _ensure() -> None:
    if not _ENSURED:
        ensure_table()


def _coerce(record: dict) -> tuple:
    """Convert a record dict to the ordered params tuple."""
    def _f(v):
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    return (
        record.get("deployment_id", ""),
        record.get("model_id", ""),
        record.get("hf_id", ""),
        record.get("engine", "vllm"),
        record.get("quantisation", ""),
        record.get("gpu_model", ""),
        int(record.get("gpu_count", 1) or 1),
        record.get("provider", ""),
        record.get("region", ""),
        record.get("status", "pending"),
        record.get("organization_id", "") or "",
        record.get("instance_id"),
        record.get("inference_endpoint"),
        record.get("health_endpoint"),
        record.get("api_key_prefix"),
        _f(record.get("hourly_rate_usd")),
        record.get("deploy_job_id"),
        record.get("failure_reason"),
        record.get("created_at"),
        record.get("ready_at"),
        1 if record.get("is_real") else 0,
    )


def save(record: dict) -> None:
    """Upsert a full deployment record. Never raises — errors are logged only."""
    _ensure()
    if not record.get("deployment_id"):
        return
    ph = _ph()
    cols = ", ".join(_COLUMNS)
    placeholders = ", ".join([ph] * len(_COLUMNS))
    updates = ", ".join(f"{c} = excluded.{c}" for c in _COLUMNS if c != "deployment_id")
    sql = (
        f"INSERT INTO deployments ({cols}) VALUES ({placeholders}) "
        f"ON CONFLICT (deployment_id) DO UPDATE SET {updates}"
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, _coerce(record))
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, _coerce(record))
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[deployment_store] save failed: {exc}")


def set_status(
    deployment_id: str,
    status: str,
    *,
    instance_id: Optional[str] = None,
    failure_reason: Optional[str] = None,
) -> None:
    """Update only the mutable status fields of a deployment. Never raises."""
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            if instance_id is not None:
                cur.execute(
                    f"UPDATE deployments SET status = {ph}, instance_id = {ph}, failure_reason = {ph} WHERE deployment_id = {ph}",
                    (status, instance_id, failure_reason, deployment_id),
                )
            else:
                cur.execute(
                    f"UPDATE deployments SET status = {ph}, failure_reason = {ph} WHERE deployment_id = {ph}",
                    (status, failure_reason, deployment_id),
                )
            conn.commit()
            cur.close()
        else:
            if instance_id is not None:
                conn.execute(
                    f"UPDATE deployments SET status = {ph}, instance_id = {ph}, failure_reason = {ph} WHERE deployment_id = {ph}",
                    (status, instance_id, failure_reason, deployment_id),
                )
            else:
                conn.execute(
                    f"UPDATE deployments SET status = {ph}, failure_reason = {ph} WHERE deployment_id = {ph}",
                    (status, failure_reason, deployment_id),
                )
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[deployment_store] set_status failed: {exc}")


def get(deployment_id: str, organization_id: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Fetch one deployment as a dict, or None.

    When ``organization_id`` is provided the lookup is tenant-scoped and returns
    None for a deployment owned by another org (or a legacy ''-owned record).
    System callers (reconciler) pass ``organization_id=None`` to read any record.
    """
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            if organization_id is not None:
                cur.execute(
                    f"SELECT * FROM deployments WHERE deployment_id = {ph} AND organization_id = {ph}",
                    (deployment_id, organization_id),
                )
            else:
                cur.execute(f"SELECT * FROM deployments WHERE deployment_id = {ph}", (deployment_id,))
            row = cur.fetchone()
            cur.close()
        else:
            if organization_id is not None:
                row = conn.execute(
                    f"SELECT * FROM deployments WHERE deployment_id = {ph} AND organization_id = {ph}",
                    (deployment_id, organization_id),
                ).fetchone()
            else:
                row = conn.execute(
                    f"SELECT * FROM deployments WHERE deployment_id = {ph}", (deployment_id,)
                ).fetchone()
        conn.close()
        return dict(row) if row else None
    except Exception as exc:
        logger.warning(f"[deployment_store] get failed: {exc}")
        return None


def load_all(organization_id: Optional[str] = None) -> list[dict[str, Any]]:
    """Load deployment records (for startup restore). Returns [] on error.

    ``organization_id=None`` (default) loads every record for the system
    reconciler; pass an org to load only that tenant's records.
    """
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            if organization_id is not None:
                cur.execute(
                    f"SELECT * FROM deployments WHERE organization_id = {ph} ORDER BY created_at",
                    (organization_id,),
                )
            else:
                cur.execute("SELECT * FROM deployments ORDER BY created_at")
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            if organization_id is not None:
                rows = [dict(r) for r in conn.execute(
                    f"SELECT * FROM deployments WHERE organization_id = {ph} ORDER BY created_at",
                    (organization_id,),
                ).fetchall()]
            else:
                rows = [dict(r) for r in conn.execute(
                    "SELECT * FROM deployments ORDER BY created_at"
                ).fetchall()]
        conn.close()
        return rows
    except Exception as exc:
        logger.warning(f"[deployment_store] load_all failed: {exc}")
        return []


def list_active() -> list[dict[str, Any]]:
    """Return deployments in a non-terminal (active) state — used by the reconciler."""
    return [r for r in load_all() if r.get("status") in ACTIVE_STATUSES]