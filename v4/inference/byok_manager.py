# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta BYOK Credential Manager — Phase 3
============================================
Secure management of customer-owned provider credentials (Bring Your Own Key).

Security rules:
- Credentials are encrypted at rest using BYOKEncryption (Fernet).
- Raw plaintext is never stored, never logged, never returned in API responses.
- Tenant isolation: credentials are scoped to organization_id + user_id.
- Every management action is recorded as an audit event.
- Soft revocation (is_active=False) and hard deletion are both supported.
- Credential versioning tracks the encryption key version used.
"""
from __future__ import annotations

import json
import logging
import os

from ..database.dsn import libpq_dsn as _libpq_dsn
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from .byok_encryption import (
    encryption_required,
    get_encryption,
    mask_credential,
)

logger = logging.getLogger("orquanta.byok.manager")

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
        # Fail closed: a PostgreSQL deployment must never silently use SQLite.
        raise RuntimeError(
            "DATABASE_URL is PostgreSQL but psycopg2-binary is not installed."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")

DDL = """
    CREATE TABLE IF NOT EXISTS provider_credentials (
        id               TEXT PRIMARY KEY,
        organization_id  TEXT NOT NULL,
        user_id          TEXT NOT NULL,
        provider_id      TEXT NOT NULL,
        credential_name  TEXT NOT NULL,
        encrypted_credential TEXT NOT NULL,
        key_version      INTEGER NOT NULL DEFAULT 1,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL,
        is_active        INTEGER NOT NULL DEFAULT 1,
        last_validated   TEXT
    )
"""

CREATE_INDEXES = [
    "CREATE INDEX IF NOT EXISTS ix_provider_credentials_org ON provider_credentials(organization_id)",
    "CREATE INDEX IF NOT EXISTS ix_provider_credentials_user ON provider_credentials(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_provider_credentials_provider ON provider_credentials(provider_id)",
    "CREATE INDEX IF NOT EXISTS ix_provider_credentials_active ON provider_credentials(is_active)",
]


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


def ensure_table() -> None:
    """Create the provider_credentials table and indexes. Idempotent."""
    # PostgreSQL schema is owned by Alembic (migrations 001-007); runtime DDL
    # is a SQLite dev/test convenience only and must not create drifting tables.
    if _USE_PG:
        return
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(DDL)
            for idx in CREATE_INDEXES:
                cur.execute(idx)
            conn.commit()
            cur.close()
        else:
            conn.execute(DDL)
            for idx in CREATE_INDEXES:
                conn.execute(idx)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[BYOK] ensure_table failed (non-fatal): {exc}")


def _row_to_dict(row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "organization_id": row["organization_id"],
        "user_id": row["user_id"],
        "provider_id": row["provider_id"],
        "credential_name": row["credential_name"],
        "encrypted_credential": row["encrypted_credential"],
        "key_version": row["key_version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "is_active": bool(row["is_active"]),
        "last_validated": row["last_validated"],
    }


class BYOKCredentialManager:
    """CRUD and lifecycle management for BYOK provider credentials."""

    def __init__(self) -> None:
        ensure_table()

    # ── Creation ──────────────────────────────────────────────────────────

    def add_credential(
        self,
        organization_id: str,
        user_id: str,
        provider_id: str,
        credential_name: str,
        plaintext_credential: str,
    ) -> dict[str, Any]:
        """Encrypt and store a new provider credential.

        Returns a safe dict (no plaintext, no encrypted value).
        Raises RuntimeError if encryption is unavailable (fail-closed).
        """
        enc = encryption_required()
        encrypted = enc.encrypt(plaintext_credential)
        cred_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()

        ph = _ph()
        sql = f"""
            INSERT INTO provider_credentials
                (id, organization_id, user_id, provider_id, credential_name,
                 encrypted_credential, key_version, created_at, updated_at, is_active, last_validated)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},NULL)
        """
        params = (
            cred_id, organization_id, user_id, provider_id, credential_name,
            encrypted, enc.key_version, now, now, True,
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
            logger.warning(f"[BYOK] add_credential DB error: {exc}")
            raise

        self._audit(
            organization_id=organization_id,
            user_id=user_id,
            action="byok_credential_added",
            detail=f"provider={provider_id} name={credential_name}",
        )
        logger.info("[BYOK] Credential added org=%s user=%s provider=%s", organization_id[:8], user_id[:8], provider_id)

        return {
            "id": cred_id,
            "organization_id": organization_id,
            "user_id": user_id,
            "provider_id": provider_id,
            "credential_name": credential_name,
            "key_version": enc.key_version,
            "created_at": now,
            "updated_at": now,
            "is_active": True,
            "last_validated": None,
            "masked": mask_credential(plaintext_credential),
        }

    # ── Retrieval (masked / safe) ─────────────────────────────────────────

    def list_credentials(
        self,
        organization_id: str,
        user_id: Optional[str] = None,
        provider_id: Optional[str] = None,
        active_only: bool = True,
        strict: bool = False,
    ) -> list[dict[str, Any]]:
        """List credentials for an organization, optionally filtered by user/provider.

        Returns safe dicts — never the encrypted value or plaintext.
        """
        ph = _ph()
        conditions = ["organization_id = " + ph]
        params: list[Any] = [organization_id]
        if user_id:
            conditions.append("user_id = " + ph)
            params.append(user_id)
        if provider_id:
            conditions.append("provider_id = " + ph)
            params.append(provider_id)
        if active_only:
            conditions.append("is_active = " + ph)
            params.append(True)

        sql = f"SELECT * FROM provider_credentials WHERE {' AND '.join(conditions)} ORDER BY created_at DESC, id DESC"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, tuple(params))
                rows = [dict(r) for r in cur.fetchall()]
                cur.close()
            else:
                rows = [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] list_credentials DB error: {exc}")
            if strict:
                raise
            return []

        return [
            {
                "id": r["id"],
                "organization_id": r["organization_id"],
                "user_id": r["user_id"],
                "provider_id": r["provider_id"],
                "credential_name": r["credential_name"],
                "key_version": r["key_version"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "is_active": bool(r["is_active"]),
                "last_validated": r["last_validated"],
                "masked": "****",  # never reveal any part of the encrypted credential
            }
            for r in rows
        ]

    def get_credential_safe(
        self,
        credential_id: str,
        organization_id: str,
    ) -> Optional[dict[str, Any]]:
        """Return a safe representation of a single credential (no secret material)."""
        ph = _ph()
        sql = f"SELECT * FROM provider_credentials WHERE id = {ph} AND organization_id = {ph}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (credential_id, organization_id))
                row = cur.fetchone()
                cur.close()
            else:
                row = conn.execute(sql, (credential_id, organization_id)).fetchone()
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] get_credential_safe DB error: {exc}")
            return None
        if not row:
            return None
        r = dict(row)
        return {
            "id": r["id"],
            "organization_id": r["organization_id"],
            "user_id": r["user_id"],
            "provider_id": r["provider_id"],
            "credential_name": r["credential_name"],
            "key_version": r["key_version"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "is_active": bool(r["is_active"]),
            "last_validated": r["last_validated"],
            "masked": "****",
        }

    # ── Decryption boundary (internal use only — never crosses API boundary) ─

    def get_decrypted_credential(
        self,
        credential_id: str,
        organization_id: str,
    ) -> Optional[str]:
        """Decrypt and return a credential plaintext.

        INTERNAL USE ONLY — called by provider adapters at inference time.
        Never exposed via HTTP API.
        """
        enc = get_encryption()
        if enc is None:
            logger.warning("[BYOK] Cannot decrypt: encryption not configured")
            return None

        ph = _ph()
        sql = f"SELECT encrypted_credential, key_version FROM provider_credentials WHERE id = {ph} AND organization_id = {ph} AND is_active = {ph}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (credential_id, organization_id, True))
                row = cur.fetchone()
                cur.close()
            else:
                row = conn.execute(sql, (credential_id, organization_id, True)).fetchone()
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] get_decrypted_credential DB error: {exc}")
            return None
        if not row:
            return None

        encrypted = row["encrypted_credential"]
        plaintext = enc.decrypt(encrypted)
        if plaintext is None:
            logger.warning("[BYOK] Decryption failed for credential %s (key rotation needed)", credential_id)
        return plaintext

    # ── Update ────────────────────────────────────────────────────────────

    def update_credential(
        self,
        credential_id: str,
        organization_id: str,
        user_id: str,
        credential_name: Optional[str] = None,
        plaintext_credential: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Update a credential's name and/or plaintext value.

        Re-encrypts when a new plaintext is provided (new key_version recorded).
        """
        enc = encryption_required()
        updates: list[str] = []
        params: list[Any] = []

        if credential_name is not None:
            updates.append("credential_name = " + _ph())
            params.append(credential_name)

        if plaintext_credential is not None:
            encrypted = enc.encrypt(plaintext_credential)
            updates.append("encrypted_credential = " + _ph())
            updates.append("key_version = " + _ph())
            params.append(encrypted)
            params.append(enc.key_version)

        if not updates:
            return self.get_credential_safe(credential_id, organization_id)

        updates.append("updated_at = " + _ph())
        params.append(datetime.now(timezone.utc).isoformat())
        params.append(credential_id)
        params.append(organization_id)

        sql = f"UPDATE provider_credentials SET {', '.join(updates)} WHERE id = {_ph()} AND organization_id = {_ph()}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, tuple(params))
                conn.commit()
                cur.close()
            else:
                conn.execute(sql, tuple(params))
                conn.commit()
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] update_credential DB error: {exc}")
            return None

        self._audit(
            organization_id=organization_id,
            user_id=user_id,
            action="byok_credential_updated",
            detail=f"credential_id={credential_id} name_updated={credential_name is not None} value_updated={plaintext_credential is not None}",
        )
        return self.get_credential_safe(credential_id, organization_id)

    # ── Revocation / deletion ─────────────────────────────────────────────

    def revoke_credential(
        self,
        credential_id: str,
        organization_id: str,
        user_id: str,
    ) -> bool:
        """Soft-revoke a credential (is_active=0). Can be re-activated."""
        ph = _ph()
        sql = f"UPDATE provider_credentials SET is_active = {_ph()}, updated_at = {_ph()} WHERE id = {_ph()} AND organization_id = {_ph()}"
        now = datetime.now(timezone.utc).isoformat()
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (False, now, credential_id, organization_id))
                rowcount = cur.rowcount
                conn.commit()
                cur.close()
            else:
                cur = conn.execute(sql, (False, now, credential_id, organization_id))
                rowcount = cur.rowcount
                conn.commit()
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] revoke_credential DB error: {exc}")
            return False

        if rowcount:
            self._audit(
                organization_id=organization_id,
                user_id=user_id,
                action="byok_credential_revoked",
                detail=f"credential_id={credential_id}",
            )
            logger.info("[BYOK] Credential revoked id=%s org=%s", credential_id[:8], organization_id[:8])
            return True
        return False

    def delete_credential(
        self,
        credential_id: str,
        organization_id: str,
        user_id: str,
    ) -> bool:
        """Hard-delete a credential (irreversible)."""
        ph = _ph()
        sql = f"DELETE FROM provider_credentials WHERE id = {_ph()} AND organization_id = {_ph()}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (credential_id, organization_id))
                rowcount = cur.rowcount
                conn.commit()
                cur.close()
            else:
                cur = conn.execute(sql, (credential_id, organization_id))
                rowcount = cur.rowcount
                conn.commit()
            conn.close()
        except Exception as exc:
            logger.warning(f"[BYOK] delete_credential DB error: {exc}")
            return False

        if rowcount:
            self._audit(
                organization_id=organization_id,
                user_id=user_id,
                action="byok_credential_deleted",
                detail=f"credential_id={credential_id}",
            )
            logger.info("[BYOK] Credential deleted id=%s org=%s", credential_id[:8], organization_id[:8])
            return True
        return False

    # ── Validation ────────────────────────────────────────────────────────

    def validate_credential(
        self,
        credential_id: str,
        organization_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        """Validate a stored credential by attempting decryption.

        Does NOT make a live provider call (that is provider-specific).
        Returns {valid: bool, reason: str}.
        """
        plaintext = self.get_decrypted_credential(credential_id, organization_id)
        if plaintext is None:
            return {"valid": False, "reason": "credential not found, inactive, or encryption unavailable"}
        if not plaintext or len(plaintext.strip()) == 0:
            return {"valid": False, "reason": "credential value is empty"}

        now = datetime.now(timezone.utc).isoformat()
        ph = _ph()
        sql = f"UPDATE provider_credentials SET last_validated = {_ph()} WHERE id = {_ph()} AND organization_id = {_ph()}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (now, credential_id, organization_id))
                conn.commit()
                cur.close()
            else:
                conn.execute(sql, (now, credential_id, organization_id))
                conn.commit()
            conn.close()
        except Exception:
            pass

        self._audit(
            organization_id=organization_id,
            user_id=user_id,
            action="byok_credential_validated",
            detail=f"credential_id={credential_id} valid=true",
        )
        return {"valid": True, "reason": "credential decrypts successfully"}

    # ── Tenant isolation check ────────────────────────────────────────────

    def credential_belongs_to_org(
        self,
        credential_id: str,
        organization_id: str,
    ) -> bool:
        """Return True if the credential exists and belongs to the given org."""
        ph = _ph()
        sql = f"SELECT 1 FROM provider_credentials WHERE id = {_ph()} AND organization_id = {_ph()}"
        try:
            conn = _get_db()
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(sql, (credential_id, organization_id))
                row = cur.fetchone()
                cur.close()
            else:
                row = conn.execute(sql, (credential_id, organization_id)).fetchone()
            conn.close()
        except Exception:
            return False
        return row is not None

    # ── Audit ─────────────────────────────────────────────────────────────

    def _audit(
        self,
        organization_id: str,
        user_id: str,
        action: str,
        detail: str,
    ) -> None:
        """Record a BYOK audit event in the audit_log table. Never raises."""
        try:
            ph = _ph()
            now = datetime.now(timezone.utc).isoformat()
            sql = f"""
                INSERT INTO audit_log
                    (id, organization_id, goal_id, job_id, agent_name, action,
                     reasoning, payload, outcome, cost_impact_usd, duration_ms,
                     safety_approved, created_at)
                VALUES ({ph},{ph},NULL,NULL,{ph},{ph},{ph},{ph},{ph},0.0,NULL,{ph},{ph})
            """
            params = (
                str(uuid.uuid4()),
                organization_id,
                "byok_manager",
                action,
                None,  # reasoning
                json.dumps({"user_id": user_id, "detail": detail[:200]}),
                "success",
                True,  # safety_approved
                now,
            )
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
            # Audit is best-effort — never block credential operations, but
            # never fail silently either.
            logger.error("[BYOK] audit write failed action=%s: %s", action, type(exc).__name__)


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_manager: Optional[BYOKCredentialManager] = None


def get_byok_manager() -> BYOKCredentialManager:
    global _manager
    if _manager is None:
        _manager = BYOKCredentialManager()
    return _manager
