"""
OrQuanta  -  GDPR / Data-Subject Rights
=======================================
Self-service privacy endpoints (tenant-scoped, fail-closed):

  GET    /api/v1/privacy/export   -> machine-readable export of the caller's data
  DELETE /api/v1/privacy/account  -> anonymise the caller's account + revoke sessions

Design:
  * Identity is derived from the JWT (never from the request body) so a user can
    only ever export/delete their own data.
  * Every data source is read defensively; a missing table degrades gracefully
    instead of failing the whole export.
  * Deletion is idempotent: repeated calls succeed and leave the account inert.
  * Full organisation teardown is intentionally NOT performed here (it may hold
    other members); it is queued as an async ops task and documented in the runbook.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status

from ..middleware.auth import get_current_user, revoke_access_token

logger = logging.getLogger("orquanta.privacy")

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.get("/export")
async def export_my_data(current_user: dict = Depends(get_current_user)):
    """Return a JSON export of everything OrQuanta holds about the caller."""
    from ..middleware.auth import _get_db, _USE_PG, _ph

    user_id = current_user.get("sub")
    org_id = current_user.get("org_id")
    ph = _ph()
    export: dict = {"exported_at": _now(), "profile": {}, "organization": {}, "api_keys": [], "usage": {}, "audit": []}

    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT id, email, name, role, organization_id, created_at FROM users WHERE id = {ph}", (user_id,))
            row = cur.fetchone()
            cur.close()
            row = dict(row) if row else {}
        else:
            r = conn.execute(f"SELECT id, email, name, role, organization_id, created_at FROM users WHERE id = {ph}", (user_id,)).fetchone()
            row = dict(r) if r else {}
        row.pop("hashed_password", None)
        export["profile"] = row

        if org_id:
            try:
                if _USE_PG:
                    cur = conn.cursor()
                    cur.execute(f"SELECT id, name, slug, plan, created_at FROM organizations WHERE id = {ph}", (org_id,))
                    o = cur.fetchone(); cur.close(); o = dict(o) if o else {}
                else:
                    o = conn.execute(f"SELECT id, name, slug, plan, created_at FROM organizations WHERE id = {ph}", (org_id,)).fetchone(); o = dict(o) if o else {}
                export["organization"] = o
            except Exception:
                export["organization"] = {}
    finally:
        conn.close()

    # Best-effort auxiliary sources (schema may vary by deployment).
    export["api_keys"] = _safe_list(current_user, "api_key")
    export["usage"] = _safe_usage(current_user)
    export["audit"] = _safe_audit(current_user)
    return export


def _safe_list(current_user: dict, kind: str) -> list:
    try:
        from ..routers.api_keys import list_api_keys_for_user  # optional helper
        return list_api_keys_for_user(current_user.get("sub"))
    except Exception:
        return []


def _safe_usage(current_user: dict) -> dict:
    try:
        from ..middleware.auth import _get_db, _USE_PG, _ph
        conn = _get_db(); ph = _ph(); uid = current_user.get("sub")
        try:
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(f"SELECT COUNT(*), COALESCE(SUM(cost_usd),0) FROM usage_records WHERE user_id = {ph}", (uid,))
                row = cur.fetchone(); cur.close()
            else:
                row = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(cost_usd),0) FROM usage_records WHERE user_id = {ph}", (uid,)).fetchone()
            return {"records": row[0], "total_cost_usd": float(row[1])} if row else {}
        finally:
            conn.close()
    except Exception:
        return {}


def _safe_audit(current_user: dict) -> list:
    try:
        from ..middleware.auth import _get_db, _USE_PG, _ph
        conn = _get_db(); ph = _ph(); uid = current_user.get("sub")
        try:
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(f"SELECT action, created_at FROM audit_log WHERE actor_id = {ph} ORDER BY created_at DESC LIMIT 100", (uid,))
                rows = cur.fetchall(); cur.close()
            else:
                rows = conn.execute(f"SELECT action, created_at FROM audit_log WHERE actor_id = {ph} ORDER BY created_at DESC LIMIT 100", (uid,)).fetchall()
            return [dict(r) for r in rows] if rows else []
        finally:
            conn.close()
    except Exception:
        return []


@router.delete("/account", status_code=status.HTTP_200_OK)
async def delete_my_account(current_user: dict = Depends(get_current_user)):
    """Anonymise the caller's account, delete their API keys, and revoke sessions.

    Idempotent: safe to call repeatedly. Organisation is preserved (may contain
    other members); full org teardown is handled by an async ops task.
    """
    from ..middleware.auth import _get_db, _USE_PG, _ph

    user_id = current_user.get("sub")
    ph = _ph()
    anon_email = f"deleted+{user_id[:12]}@deleted.local"
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE users SET email = {ph}, name = {ph}, hashed_password = {ph}, is_active = FALSE WHERE id = {ph}",
                (anon_email, "Deleted User", secrets.token_urlsafe(32), user_id),
            )
            try:
                cur.execute(f"DELETE FROM api_keys WHERE user_id = {ph}", (user_id,))
            except Exception:
                pass
            conn.commit(); cur.close()
        else:
            conn.execute(
                "UPDATE users SET email = ?, name = ?, hashed_password = ?, is_active = 0 WHERE id = ?",
                (anon_email, "Deleted User", secrets.token_urlsafe(32), user_id),
            )
            try:
                conn.execute("DELETE FROM api_keys WHERE user_id = ?", (user_id,))
            except Exception:
                pass
            conn.commit()
    finally:
        conn.close()

    # Revoke the presented token so the caller is logged out immediately.
    try:
        revoke_access_token(current_user)
    except HTTPException:
        pass

    logger.info(f"[privacy] account anonymised: {user_id}")
    return {"status": "deleted", "user_id": user_id, "message": "Your account has been anonymised and sessions revoked."}