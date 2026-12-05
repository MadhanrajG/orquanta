"""
OrQuanta  -  User API Key Management

Endpoints:
  POST   /api/v1/api-keys          Create a new API key (returned ONCE  -  store it)
  GET    /api/v1/api-keys          List keys for the authenticated user (no secrets)
  DELETE /api/v1/api-keys/{key_id} Revoke a key

Key format:  sk-orq-<16-char-user-prefix>-<32-char-random>
Storage:     SHA-256 hash only  -  plaintext never stored after creation
Auth:        Bearer sk-orq-... in Authorization header works everywhere JWT does

Canonical schema (matches 001_initial_schema.py and database/models.py):
  id              UUID PRIMARY KEY
  organization_id UUID REFERENCES organizations(id) ON DELETE CASCADE
  user_id         UUID REFERENCES users(id) ON DELETE CASCADE
  name            VARCHAR(200) NOT NULL
  key_prefix      VARCHAR(20) NOT NULL
  key_hash        VARCHAR(200) NOT NULL UNIQUE
  scopes          JSON/ARRAY NOT NULL DEFAULT '["read"]'
  expires_at      TIMESTAMPTZ
  last_used_at    TIMESTAMPTZ
  is_active       BOOLEAN NOT NULL DEFAULT TRUE
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
"""
from __future__ import annotations

import hashlib
import logging
import os

from ...database.dsn import libpq_dsn as _libpq_dsn
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ..middleware.rate_limit import rate_limit_dependency

logger = logging.getLogger("orquanta.api_keys")
router = APIRouter(prefix="/api/v1/api-keys", tags=["API Keys"])

_DATABASE_URL = os.getenv("DATABASE_URL", "")
# Accept all common SQLAlchemy PostgreSQL URL prefixes (sync + async drivers)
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
        logger.info("APIKeys: PostgreSQL mode (DATABASE_URL detected)")
    except ImportError as exc:
        # Fail closed: a configured PostgreSQL deployment must never
        # silently fall back to SQLite.
        raise RuntimeError(
            "DATABASE_URL is configured for PostgreSQL but psycopg2-binary "
            "is not installed. Refusing to start to avoid silent SQLite fallback."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db") if not _USE_PG else None


def _get_db():
    """Return a database connection  -  PostgreSQL in prod, SQLite in dev."""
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


def _ph() -> str:
    """Parameter placeholder  -  %s for PostgreSQL, ? for SQLite."""
    return "%s" if _USE_PG else "?"


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _generate_key_id() -> str:
    """Generate a UUID for the API key."""
    return str(uuid.uuid4())


def _create_key_in_db(user_id: str, organization_id: str | None, name: str, scopes: list[str]) -> tuple[str, str]:
    """Generate key, store hash, return (key_id, full_key)."""
    key_id = _generate_key_id()
    random_part = secrets.token_urlsafe(24)
    prefix = user_id[:8].replace("-", "")
    full_key = f"sk-orq-{prefix}-{random_part}"
    key_hash = _hash_key(full_key)
    key_prefix = full_key[:18]
    now = datetime.now(timezone.utc).isoformat()
    ph = _ph()

    conn = _get_db()
    sql = (
        f"INSERT INTO api_keys (id, organization_id, user_id, name, key_prefix, key_hash, scopes, expires_at, last_used_at, is_active, created_at) "
        f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"
    )
    # scopes as JSON array for both PG and SQLite
    import json
    scopes_json = json.dumps(scopes)
    params = (key_id, organization_id, user_id, name, key_prefix, key_hash, scopes_json, None, None, True, now)

    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
    finally:
        conn.close()
    return key_id, full_key


def lookup_api_key(raw_key: str) -> dict[str, Any] | None:
    """Given a raw key, return user dict or None. Also updates last_used_at."""
    key_hash = _hash_key(raw_key)
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"SELECT ak.id, ak.user_id, ak.organization_id, ak.scopes, u.email, u.role FROM api_keys ak "
                f"JOIN users u ON u.id = ak.user_id "
                f"WHERE ak.key_hash = {ph} AND ak.is_active = true AND u.is_active = true "
                f"AND (ak.expires_at IS NULL OR ak.expires_at > NOW())", (key_hash,))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(
                f"SELECT ak.id, ak.user_id, ak.organization_id, ak.scopes, u.email, u.role FROM api_keys ak "
                f"JOIN users u ON u.id = ak.user_id "
                f"WHERE ak.key_hash = {ph} AND ak.is_active = 1 AND u.is_active = 1 "
                f"AND (ak.expires_at IS NULL OR ak.expires_at > {ph})",
                (key_hash, datetime.now(timezone.utc).isoformat())).fetchone()

        if row:
            row = dict(row)
            import json
            scopes = row.get("scopes")
            if isinstance(scopes, str):
                try:
                    scopes = json.loads(scopes)
                except Exception:
                    scopes = ["read"]
            elif scopes is None:
                scopes = ["read"]
            org_id = row.get("organization_id")
            if org_id is None:
                logger.warning(f"API key {row.get('id')} has no organisation; failing closed")
                return None
            # Update last_used_at (fire-and-forget)
            try:
                now = datetime.now(timezone.utc).isoformat()
                if _USE_PG:
                    cur2 = conn.cursor()
                    cur2.execute(f"UPDATE api_keys SET last_used_at = {ph} WHERE key_hash = {ph}",
                                 (now, key_hash))
                    conn.commit()
                    cur2.close()
                else:
                    conn.execute(f"UPDATE api_keys SET last_used_at = {ph} WHERE key_hash = {ph}",
                                 (now, key_hash))
                    conn.commit()
            except Exception:
                pass
        conn.close()
        if row:
            return {"sub": row["user_id"], "email": row["email"],
                    "role": row.get("role", "user"), "auth_method": "api_key",
                    "org_id": row.get("organization_id"), "scopes": scopes,
                    "key_id": row.get("id")}
        return None
    except Exception as exc:
        logger.warning(f"[APIKeys] lookup failed: {exc}")
        return None


def _list_keys_for_user(user_id: str) -> list[dict]:
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"SELECT id, name, key_prefix, created_at, last_used_at, is_active, scopes, expires_at "
                f"FROM api_keys WHERE user_id = {ph} AND is_active = true ORDER BY created_at DESC",
                (user_id,))
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute(
                f"SELECT id, name, key_prefix, created_at, last_used_at, is_active, scopes, expires_at "
                f"FROM api_keys WHERE user_id = {ph} AND is_active = 1 ORDER BY created_at DESC",
                (user_id,)).fetchall()]
        conn.close()
        return rows
    except Exception as exc:
        logger.warning(f"[APIKeys] list failed: {exc}")
        return []


def _revoke_key(key_id: str, user_id: str) -> bool:
    ph = _ph()
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"UPDATE api_keys SET is_active = false WHERE id = {ph} AND user_id = {ph}",
                        (key_id, user_id))
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            cur = conn.execute(
                f"UPDATE api_keys SET is_active = 0 WHERE id = {ph} AND user_id = {ph}",
                (key_id, user_id))
            affected = cur.rowcount
            conn.commit()
        conn.close()
        return affected > 0
    except Exception as exc:
        logger.warning(f"[APIKeys] revoke failed: {exc}")
        return False


# --- Schemas ------------------------------------------------------------------

class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80,
                      description="Human-readable label, e.g. 'CI pipeline'")
    scopes: list[str] = Field(default=["read"], description="Permission scopes")


class ApiKeyOut(BaseModel):
    key_id: str = Field(alias="id")
    name: str
    key_prefix: str
    created_at: str
    last_used_at: str | None = None
    is_active: bool
    scopes: list[str] = []
    expires_at: str | None = None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(..., description="Full API key  -  shown ONCE, store it securely")


# --- Routes -------------------------------------------------------------------

@router.post("", response_model=ApiKeyCreated, status_code=201,
             summary="Create API key  -  returned once, store immediately")
@router.post("/", response_model=ApiKeyCreated, status_code=201,
             summary="Create API key  -  returned once, store immediately")
async def create_api_key(
    body: ApiKeyCreate,
    user: dict = Depends(get_current_user),
    _: None = Depends(rate_limit_dependency),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")

    # Max 10 active keys per user
    existing = _list_keys_for_user(user_id)
    if len(existing) >= 10:
        raise HTTPException(status_code=429, detail="Maximum 10 active API keys per user.")

    key_id, full_key = _create_key_in_db(user_id, organization_id, body.name, body.scopes)
    logger.info(f"[APIKeys] Created key '{body.name}' for user {user.get('email')}")
    return ApiKeyCreated(
        id=key_id,
        name=body.name,
        key_prefix=full_key[:18] + "...",
        created_at=datetime.now(timezone.utc).isoformat(),
        last_used_at=None,
        is_active=True,
        scopes=body.scopes,
        expires_at=None,
        key=full_key,
    )


@router.get("")
@router.get("/", response_model=list[ApiKeyOut], summary="List your API keys")
async def list_api_keys(user: dict = Depends(get_current_user)):
    rows = _list_keys_for_user(user["sub"])
    # Convert scopes from JSON string to list for each row
    import json
    for r in rows:
        if isinstance(r.get("scopes"), str):
            try:
                r["scopes"] = json.loads(r["scopes"])
            except Exception:
                r["scopes"] = ["read"]
        elif r.get("scopes") is None:
            r["scopes"] = ["read"]
        # Convert is_active from int to bool for SQLite
        if isinstance(r.get("is_active"), int):
            r["is_active"] = bool(r["is_active"])
    return [ApiKeyOut(**r) for r in rows]


@router.delete("/{key_id}", status_code=204, summary="Revoke an API key")
async def revoke_api_key(key_id: str, user: dict = Depends(get_current_user)):
    if not _revoke_key(key_id, user["sub"]):
        raise HTTPException(status_code=404, detail="Key not found or already revoked.")
    logger.info(f"[APIKeys] Revoked {key_id} for {user.get('email')}")