# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Virtual Inference Key Persistence
===========================================
Durable storage for inference virtual API keys (backing inference/gateway.py
`_VIRTUAL_KEYS`, formerly in-memory only — audit finding M-001).

Security:
- Only the SHA-256 hash of a key is ever stored. Raw keys are NEVER persisted.
- Mirrors the raw-SQL psycopg2/SQLite pattern used by database/persistence.py
  (no new dependencies, same transaction model).

State (budgets, spend, revocations) now survives API restarts instead of being
silently reset to zero on every process start.
"""
from __future__ import annotations

import json
import logging
import os

from ..database.dsn import libpq_dsn as _libpq_dsn
from typing import Any, Optional

logger = logging.getLogger("orquanta.inference.gateway_db")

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
    CREATE TABLE IF NOT EXISTS virtual_api_keys (
        key_hash        TEXT PRIMARY KEY,
        user_id         TEXT NOT NULL DEFAULT '',
        org_id          TEXT NOT NULL DEFAULT '',
        models          TEXT NOT NULL DEFAULT '[\"*\"]',
        budget_usd      REAL NOT NULL DEFAULT 0.0,
        spent_usd       REAL NOT NULL DEFAULT 0.0,
        rate_limit_rpm  INTEGER NOT NULL DEFAULT 60,
        created_at      TEXT NOT NULL DEFAULT '',
        expires_at      TEXT,
        revoked         INTEGER NOT NULL DEFAULT 0,
        last_used_at    TEXT
    )
"""


def ensure_table() -> None:
    """Create the virtual_api_keys table if it does not exist. Idempotent."""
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
            conn.commit()
        conn.close()
        _ENSURED = True
    except Exception as exc:
        logger.warning(f"[gateway_db] ensure_table failed (non-fatal): {exc}")


def _ensure() -> None:
    if not _ENSURED:
        ensure_table()


def upsert_key(
    key_hash: str,
    user_id: str,
    org_id: str,
    models: list[str],
    budget_usd: float,
    rate_limit_rpm: int,
    created_at: str,
    expires_at: Optional[str] = None,
) -> None:
    """Insert or update a virtual key. Never raises — errors are logged only."""
    _ensure()
    ph = _ph()
    models_json = json.dumps(models or ["*"])
    sql = f"""
        INSERT INTO virtual_api_keys
            (key_hash, user_id, org_id, models, budget_usd, spent_usd,
             rate_limit_rpm, created_at, expires_at, revoked)
        VALUES ({ph},{ph},{ph},{ph},{ph},0.0,{ph},{ph},{ph},0)
        ON CONFLICT (key_hash) DO UPDATE SET
            user_id        = excluded.user_id,
            org_id         = excluded.org_id,
            models         = excluded.models,
            budget_usd     = excluded.budget_usd,
            rate_limit_rpm = excluded.rate_limit_rpm,
            expires_at     = excluded.expires_at
    """
    params = (
        key_hash, user_id, org_id, models_json, float(budget_usd),
        int(rate_limit_rpm), created_at, expires_at,
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[gateway_db] upsert_key failed: {exc}")


def get_key(key_hash: str) -> Optional[dict[str, Any]]:
    """Fetch a single key row as a dict. Returns None on miss/error."""
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM virtual_api_keys WHERE key_hash = {ph}", (key_hash,))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(
                f"SELECT * FROM virtual_api_keys WHERE key_hash = {ph}", (key_hash,)
            ).fetchone()
        conn.close()
        return dict(row) if row else None
    except Exception as exc:
        logger.warning(f"[gateway_db] get_key failed: {exc}")
        return None


def add_spend(key_hash: str, delta_usd: float) -> None:
    """Atomically increment spent_usd (concurrency-safe at the DB level). Never raises."""
    if delta_usd <= 0:
        return
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE virtual_api_keys SET spent_usd = spent_usd + {ph} WHERE key_hash = {ph}",
                (float(delta_usd), key_hash),
            )
            conn.commit()
            cur.close()
        else:
            conn.execute(
                f"UPDATE virtual_api_keys SET spent_usd = spent_usd + {ph} WHERE key_hash = {ph}",
                (float(delta_usd), key_hash),
            )
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[gateway_db] add_spend failed: {exc}")


def set_revoked(key_hash: str, revoked: bool = True) -> None:
    """Mark a key revoked (or un-revoked). Never raises."""
    _ensure()
    ph = _ph()
    try:
        conn = _get_db()
        val = 1 if revoked else 0
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE virtual_api_keys SET revoked = {ph} WHERE key_hash = {ph}",
                (val, key_hash),
            )
            conn.commit()
            cur.close()
        else:
            conn.execute(
                f"UPDATE virtual_api_keys SET revoked = {ph} WHERE key_hash = {ph}",
                (val, key_hash),
            )
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[gateway_db] set_revoked failed: {exc}")


def load_all() -> list[dict[str, Any]]:
    """Load all virtual keys (for startup restore). Returns [] on error."""
    _ensure()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute("SELECT * FROM virtual_api_keys")
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute("SELECT * FROM virtual_api_keys").fetchall()]
        conn.close()
        for r in rows:
            try:
                r["models"] = json.loads(r.get("models") or '["*"]')
            except Exception:
                r["models"] = ["*"]
        return rows
    except Exception as exc:
        logger.warning(f"[gateway_db] load_all failed: {exc}")
        return []