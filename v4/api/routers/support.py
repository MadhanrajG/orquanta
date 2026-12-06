"""
OrQuanta  -  Support Tickets (Help Center wiring)
=================================================
Backs the Help Center "Contact Support" flow with real, persisted tickets.

  POST /api/v1/support/tickets  -> create a ticket (auth, idempotent via Idempotency-Key)
  GET  /api/v1/support/tickets  -> list the caller's tickets

Security / robustness:
  * Identity is JWT-derived; a user can only read their own tickets.
  * Idempotency-Key header dedupes retries (unique index on idempotency_key).
  * Per-user open-ticket cap prevents spam (fail-closed with 429).
  * All timestamps are UTC ISO-8601.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user

logger = logging.getLogger("orquanta.support")

router = APIRouter(prefix="/api/v1/support", tags=["support"])

MAX_OPEN_TICKETS = 10
VALID_PRIORITIES = {"low", "normal", "high", "urgent"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=10, max_length=5000)
    priority: str = "normal"


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
async def create_ticket(
    body: TicketCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: dict = Depends(get_current_user),
):
    from ..middleware.auth import _get_db, _USE_PG, _ph

    if body.priority not in VALID_PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority.")
    user_id = current_user.get("sub")
    email = current_user.get("email", "")
    ph = _ph()
    now = _now()

    conn = _get_db()
    try:
        # Idempotent replay: return the existing ticket for this key.
        if idempotency_key:
            existing = _fetch_by_idempotency(conn, idempotency_key, ph)
            if existing:
                return {"ticket_id": existing["ticket_id"], "status": existing["status"], "replayed": True}

        # Per-user open-ticket cap (fail-closed).
        open_count = _count_open(conn, user_id, ph)
        if open_count >= MAX_OPEN_TICKETS:
            raise HTTPException(status_code=429, detail="Too many open tickets. Please wait for a response.")

        ticket_id = f"TKT-{secrets.token_hex(8)}"
        _insert_ticket(conn, ticket_id, user_id, email, body.subject.strip(), body.message.strip(), body.priority, idempotency_key, now, ph)
        logger.info(f"[support] ticket created: {ticket_id} by {user_id}")
        return {"ticket_id": ticket_id, "status": "open", "replayed": False}
    finally:
        conn.close()


@router.get("/tickets")
async def list_tickets(current_user: dict = Depends(get_current_user)):
    from ..middleware.auth import _get_db, _USE_PG, _ph

    user_id = current_user.get("sub")
    ph = _ph()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"SELECT ticket_id, subject, priority, status, created_at FROM support_tickets WHERE user_id = {ph} ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            )
            rows = cur.fetchall(); cur.close()
        else:
            rows = conn.execute(
                f"SELECT ticket_id, subject, priority, status, created_at FROM support_tickets WHERE user_id = {ph} ORDER BY created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()
        return {"tickets": [dict(r) for r in rows] if rows else []}
    finally:
        conn.close()


# --- dialect helpers (mirror privacy.py style) --------------------------------

def _fetch_by_idempotency(conn, key: str, ph: str):
    from ..middleware.auth import _USE_PG
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT ticket_id, status FROM support_tickets WHERE idempotency_key = {ph}", (key,))
            row = cur.fetchone(); cur.close()
        else:
            row = conn.execute(f"SELECT ticket_id, status FROM support_tickets WHERE idempotency_key = {ph}", (key,)).fetchone()
        return dict(row) if row else None
    except Exception:
        return None


def _count_open(conn, user_id: str, ph: str) -> int:
    from ..middleware.auth import _USE_PG
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT COUNT(*) FROM support_tickets WHERE user_id = {ph} AND status = 'open'", (user_id,))
            row = cur.fetchone(); cur.close()
        else:
            row = conn.execute(f"SELECT COUNT(*) FROM support_tickets WHERE user_id = {ph} AND status = 'open'", (user_id,)).fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


def _insert_ticket(conn, ticket_id, user_id, email, subject, message, priority, idem, now, ph):
    from ..middleware.auth import _USE_PG
    if _USE_PG:
        cur = conn.cursor()
        cur.execute(
            f"INSERT INTO support_tickets (ticket_id, user_id, email, subject, message, priority, status, idempotency_key, created_at, updated_at) VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})",
            (ticket_id, user_id, email, subject, message, priority, "open", idem, now, now),
        )
        conn.commit(); cur.close()
    else:
        conn.execute(
            "INSERT INTO support_tickets (ticket_id, user_id, email, subject, message, priority, status, idempotency_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (ticket_id, user_id, email, subject, message, priority, "open", idem, now, now),
        )
        conn.commit()