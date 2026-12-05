"""
OrQuanta  -  Webhook Automation Router (OpenClaw-inspired)

Endpoints:
  POST   /api/v1/webhooks              Register a webhook
  GET    /api/v1/webhooks              List user webhooks
  DELETE /api/v1/webhooks/{id}         Remove a webhook
  POST   /api/v1/webhooks/{id}/test    Test-fire a webhook
  POST   /api/v1/webhooks/inbound/{token}  Inbound trigger (starts a job)
  GET    /api/v1/webhooks/{id}/deliveries  Delivery log

HMAC-SHA256 signed outbound payloads:
  Header: X-OrQuanta-Signature: sha256=<hex>
  Header: X-OrQuanta-Event: job_completed
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, HttpUrl

from ..middleware.auth import get_current_user

logger = logging.getLogger("orquanta.webhooks")

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])

WEBHOOK_SIGNING_SECRET = os.getenv("WEBHOOK_SIGNING_SECRET", secrets.token_hex(32))
APP_URL = os.getenv("APP_URL", "https://orquanta.com")


def _get_persistence():
    """Lazy import to avoid test collection issues."""
    from ...database.persistence import (
        create_webhook_record,
        delete_webhook_record,
        get_webhook_by_inbound_token,
        get_webhook_record,
        list_active_webhooks_for_event,
        list_webhook_deliveries,
        list_webhook_records,
        record_webhook_delivery,
        set_webhook_disabled,
        update_webhook_record,
    )
    return {
        "create_webhook_record": create_webhook_record,
        "delete_webhook_record": delete_webhook_record,
        "get_webhook_by_inbound_token": get_webhook_by_inbound_token,
        "get_webhook_record": get_webhook_record,
        "list_active_webhooks_for_event": list_active_webhooks_for_event,
        "list_webhook_deliveries": list_webhook_deliveries,
        "list_webhook_records": list_webhook_records,
        "record_webhook_delivery": record_webhook_delivery,
        "set_webhook_disabled": set_webhook_disabled,
        "update_webhook_record": update_webhook_record,
    }


def _owns_webhook(hook: dict[str, Any] | None, user: dict[str, Any]) -> bool:
    if not hook:
        return False
    if hook.get("user_id") != user.get("sub"):
        return False
    hook_org = hook.get("organization_id")
    user_org = user.get("org_id")
    if hook_org and user_org and hook_org != user_org:
        return False
    return True


# --- Schemas -----------------------------------------------------------------

class WebhookCreate(BaseModel):
    url: HttpUrl
    events: list[str] = ["job_completed", "job_failed", "cost_alert"]
    description: str = ""
    secret: str = ""   # User-supplied secret for their own HMAC verification


class WebhookOut(BaseModel):
    id: str
    url: str
    signing_secret: str | None = None   # returned once, at creation only
    events: list[str]
    description: str
    created_at: str
    last_delivery: str | None = None
    delivery_count: int = 0
    inbound_url: str
    disabled: bool = False


CurrentUser = Annotated[dict, Depends(get_current_user)]


# --- Routes ------------------------------------------------------------------

@router.post("", response_model=WebhookOut, status_code=201)
@router.post("/", response_model=WebhookOut, status_code=201)
async def create_webhook(body: WebhookCreate, user: CurrentUser):
    """Register a new outbound webhook."""
    import asyncio
    from ...security.safe_http import UnsafeDestination, resolve_public
    pers = _get_persistence()
    try:
        await asyncio.to_thread(resolve_public, str(body.url))
    except UnsafeDestination as exc:
        raise HTTPException(status_code=400, detail=f"Webhook URL rejected: {exc}")
    wid = f"wh-{secrets.token_hex(8)}"
    token = secrets.token_urlsafe(24)
    record = {
        "id": wid,
        "user_id": user["sub"],
        "organization_id": user.get("org_id"),
        "url": str(body.url),
        "events": body.events,
        "description": body.description,
        # Per-webhook secret: never share one platform-wide HMAC key across tenants.
        "secret": body.secret or secrets.token_urlsafe(32),
        "inbound_token": token,
        "disabled": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_delivery": None,
        "delivery_count": 0,
    }
    persisted = pers["create_webhook_record"](record)
    logger.info(f"[Webhooks] Registered {wid} for {user['sub']}")
    out = _to_out(persisted)
    out.signing_secret = persisted["secret"]
    return out


@router.get("")
@router.get("/", response_model=list[WebhookOut])
async def list_webhooks(user: CurrentUser):
    """List all webhooks for the current user."""
    pers = _get_persistence()
    hooks = pers["list_webhook_records"](user["sub"], organization_id=user.get("org_id"))
    return [_to_out(w) for w in hooks]


@router.delete("/{webhook_id}", status_code=204)
async def delete_webhook(webhook_id: str, user: CurrentUser):
    """Remove a webhook."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")
    pers["delete_webhook_record"](webhook_id)


@router.patch("/{webhook_id}", response_model=WebhookOut)
async def update_webhook(webhook_id: str, body: WebhookCreate, user: CurrentUser):
    """Update webhook configuration (URL, events, description)."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")
    import asyncio
    from ...security.safe_http import UnsafeDestination, resolve_public
    try:
        await asyncio.to_thread(resolve_public, str(body.url))
    except UnsafeDestination as exc:
        raise HTTPException(status_code=400, detail=f"Webhook URL rejected: {exc}")
    updated = pers["update_webhook_record"](webhook_id, str(body.url), body.events, body.description)
    logger.info(f"[Webhooks] Updated {webhook_id} for {user['sub']}")
    return _to_out(updated or hook)


@router.post("/{webhook_id}/enable", status_code=204)
async def enable_webhook(webhook_id: str, user: CurrentUser):
    """Enable a webhook (resume deliveries)."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")
    pers["set_webhook_disabled"](webhook_id, False)
    logger.info(f"[Webhooks] Enabled {webhook_id} for {user['sub']}")


@router.post("/{webhook_id}/disable", status_code=204)
async def disable_webhook(webhook_id: str, user: CurrentUser):
    """Disable a webhook (suspend deliveries)."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")
    pers["set_webhook_disabled"](webhook_id, True)
    logger.info(f"[Webhooks] Disabled {webhook_id} for {user['sub']}")


@router.post("/{webhook_id}/test", status_code=200)
async def test_webhook(webhook_id: str, user: CurrentUser):
    """Test-fire a webhook with a sample job_completed event."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")

    test_payload = {
        "event": "job_completed",
        "job_id": "job-test-0000",
        "goal_summary": "Fine-tune LLaMA 3 8B on customer support data",
        "gpu_type": "A100 80GB",
        "provider": "Lambda Labs",
        "duration_min": 45.2,
        "cost_usd": 1.49,
        "saved_usd": 3.21,
        "ts": time.time(),
        "test": True,
    }
    success, status_code, resp_body = await _fire_webhook(hook, "job_completed", test_payload, max_attempts=1)
    return {
        "success": success,
        "http_status": status_code,
        "response": resp_body[:200] if resp_body else None,
    }


@router.get("/{webhook_id}/deliveries")
async def get_deliveries(webhook_id: str, user: CurrentUser):
    """Get delivery log for a webhook."""
    pers = _get_persistence()
    hook = pers["get_webhook_record"](webhook_id)
    if not _owns_webhook(hook, user):
        raise HTTPException(status_code=404, detail="Webhook not found")
    return pers["list_webhook_deliveries"](webhook_id, limit=50)


@router.post("/inbound/{token}", status_code=202)
async def inbound_trigger(token: str, request: Request):
    """
    Inbound webhook  -  external systems POST here to trigger an OrQuanta job.

    Expected JSON body:
      { "goal": "Fine-tune LLaMA 3 8B...", "budget_usd": 50, "gpu_type": "A100" }

    Returns: { "job_id": "job-xxxx", "status": "queued" }
    """
    pers = _get_persistence()
    hook = pers["get_webhook_by_inbound_token"](token)
    if not hook or hook.get("disabled"):
        raise HTTPException(status_code=403, detail="Invalid inbound token")
    user_id = hook["user_id"]

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    goal = body.get("goal", "")
    if not goal:
        raise HTTPException(status_code=400, detail="'goal' field is required")

    logger.info(f"[Webhooks] Inbound trigger from {user_id}: {goal[:60]}")
    try:
        from ..routers.goals import get_orchestrator
        orchestrator = get_orchestrator()
        goal_id = await orchestrator.submit_goal(
            raw_text=goal[:2000],
            user_id=user_id,
        )
    except Exception as exc:
        logger.error(f"[Webhooks] Inbound goal submission failed: {exc}")
        raise HTTPException(status_code=500, detail="Failed to queue goal")

    return {
        "goal_id": goal_id,
        "status": "accepted",
        "goal": goal[:120],
        "message": "Goal accepted  -  check dashboard for status",
        "dashboard_url": f"{APP_URL}/app",
    }


# --- Internal: fire a webhook ------------------------------------------------

async def dispatch_event(event_type: str, data: dict[str, Any], user_id: str | None = None) -> None:
    """
    Fire all registered webhooks for an event.
    Called by agents after job completion/failure/cost alert.
    """
    pers = _get_persistence()
    targets = pers["list_active_webhooks_for_event"](event_type, user_id=user_id)
    for hook in targets:
        payload = {"event": event_type, "ts": time.time(), **data}
        await _fire_webhook(hook, event_type, payload)


async def _fire_webhook(
    hook: dict, event_type: str, payload: dict, max_attempts: int = 2
) -> tuple[bool, int, str]:
    """Send a signed POST with bounded retry and durable delivery logging."""
    import asyncio as _asyncio

    body = json.dumps(payload, default=str)
    sig = _sign(body, hook["secret"])
    delivery_key = f"deliv-{secrets.token_hex(8)}"

    headers = {
        "Content-Type": "application/json",
        "X-OrQuanta-Signature": f"sha256={sig}",
        "X-OrQuanta-Event": event_type,
        "X-OrQuanta-Delivery": delivery_key,
        "User-Agent": "OrQuanta-Webhook/1.0",
    }

    delivery = {
        "id": secrets.token_hex(6),
        "event": event_type,
        "url": hook["url"],
        "attempted_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
        "http_status": None,
        "response": None,
        "delivery_key": delivery_key,
    }

    success = False
    for attempt in range(1, max(1, max_attempts) + 1):
        delivery["attempted_at"] = datetime.now(timezone.utc).isoformat()
        try:
            from ...security.safe_http import safe_request
            resp = await safe_request("POST", hook["url"], content=body, headers=headers, timeout=15.0)
            success = resp.status_code < 400
            delivery["http_status"] = resp.status_code
            delivery["response"] = resp.text[:300]
            delivery["status"] = "success" if success else "failed"
            if success or resp.status_code < 500:
                break
        except Exception as exc:
            delivery["status"] = "error"
            delivery["response"] = str(exc)[:200]
            success = False
        if attempt < max_attempts:
            await _asyncio.sleep(0.25 * attempt)

    try:
        pers = _get_persistence()
        pers["record_webhook_delivery"](hook["id"], delivery)
    except Exception as exc:
        logger.warning(f"[Webhooks] Failed to persist delivery log for {hook['id']}: {exc}")

    logger.info(f"[Webhooks] {delivery['status']} -> {hook['url']} ({delivery.get('http_status')})")
    return success, delivery.get("http_status") or 0, delivery.get("response") or ""


def _sign(body: str, secret: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def _to_out(w: dict) -> WebhookOut:
    return WebhookOut(
        id=w["id"],
        url=w["url"],
        events=w["events"],
        description=w.get("description", ""),
        created_at=w["created_at"],
        last_delivery=w.get("last_delivery"),
        delivery_count=w.get("delivery_count", 0),
        inbound_url=f"{APP_URL}/api/v1/webhooks/inbound/{w['inbound_token']}",
        disabled=w.get("disabled", False),
    )
