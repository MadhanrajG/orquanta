"""
OrQuanta Agentic v1.0  -  WebSocket Agent Reasoning Stream

Real-time streaming of agent reasoning steps to the frontend dashboard.
Clients subscribe to a WebSocket at /ws/agent-stream and receive
live JSON messages as agents think, act, and observe.

Authentication: Clients must supply a valid JWT token as a query parameter:
    ws://host/ws/agent-stream?token=<jwt>
Connections without a valid token are rejected with code 4001.

SECURITY NOTE: Passing the JWT as a query parameter means it may appear in
HTTP access logs, proxy logs, browser history, and Referer headers. In
production, terminate TLS at the ingress and configure access-log redaction
for the `token` query parameter. An alternative is to pass the token via the
`Sec-WebSocket-Protocol` header (e.g. `Sec-WebSocket-Protocol: bearer.<jwt>`),
which is not logged by most access-log formats.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Query

# Single JWT authority: the same decode + user/org checks as HTTP requests.
from ..middleware.auth import decode_token, load_user_context

logger = logging.getLogger("orquanta.ws")
router = APIRouter(tags=["WebSocket"])

# Optional: allow public/demo access when explicitly configured
WS_AUTH_REQUIRED = os.getenv("WS_AUTH_REQUIRED", "true").lower() != "false"


def _extract_token(ws: WebSocket) -> str | None:
    """Extract JWT from query param or Sec-WebSocket-Protocol header.

    The query param is the documented method but may appear in access logs.
    The Sec-WebSocket-Protocol header (format: bearer.<jwt>) is not logged
    by most access-log formats and is preferred in production behind TLS.
    """
    token = ws.query_params.get("token")
    if token:
        return token
    protocol = ws.headers.get("sec-websocket-protocol", "")
    if protocol.startswith("bearer."):
        return protocol[len("bearer."):]
    return None


def _verify_ws_token(token: str | None) -> dict | None:
    """Validate a WebSocket JWT with the canonical HTTP token contract.

    Returns the user payload (with org_id) or None. Enforces signature, expiry,
    issuer/audience, token type, revocation (fail-closed) and that the user is
    active and belongs to an organisation.
    """
    if not token:
        return None
    try:
        return load_user_context(decode_token(token))
    except HTTPException as exc:
        logger.warning(f"[WS] Rejected connection: {exc.detail}")
        return None


class ConnectionManager:
    """Manages active WebSocket connections and broadcasts messages."""

    def __init__(self) -> None:
        self._connections: list[WebSocket] = []
        self._org_of: dict[int, str | None] = {}

    async def connect(self, ws: WebSocket, org_id: str | None = None, subprotocol: str | None = None) -> None:
        if subprotocol:
            await ws.accept(subprotocol=subprotocol)
        else:
            await ws.accept()
        self._connections.append(ws)
        self._org_of[id(ws)] = org_id
        try:
            from ..prometheus_metrics import track_ws_connection
            track_ws_connection(True)
        except Exception:
            pass
        logger.info(f"WebSocket connected. Total clients: {len(self._connections)}")

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self._connections:
            self._connections.remove(ws)
            try:
                from ..prometheus_metrics import track_ws_connection
                track_ws_connection(False)
            except Exception:
                pass
        self._org_of.pop(id(ws), None)
        logger.info(f"WebSocket disconnected. Remaining clients: {len(self._connections)}")

    async def broadcast(self, message: dict[str, Any]) -> None:
        """Broadcast a JSON message.

        Tenant isolation: a message carrying ``organization_id`` is delivered
        only to sockets authenticated for that organisation. Untagged messages
        (platform-wide agent status / alerts) go to every client.
        """
        data = json.dumps(message)
        target_org = message.get("organization_id")
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            if target_org is not None and self._org_of.get(id(ws)) != target_org:
                continue
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    async def send_to(self, ws: WebSocket, message: dict[str, Any]) -> None:
        """Send a message to a specific client."""
        try:
            await ws.send_text(json.dumps(message))
        except Exception as exc:
            logger.warning(f"Failed to send WS message: {exc}")
            self.disconnect(ws)

    @property
    def client_count(self) -> int:
        return len(self._connections)


# Module-level manager (shared across the app)
manager = ConnectionManager()


@router.websocket("/ws/agent-stream")
async def agent_stream(
    ws: WebSocket,
    token: str | None = Query(default=None, description="JWT auth token"),
) -> None:
    """WebSocket endpoint for live agent reasoning feed.

    Requires a valid JWT token as the `token` query parameter or via the
    `Sec-WebSocket-Protocol: bearer.<jwt>` header.
    Example: ws://host/ws/agent-stream?token=<your-jwt>

    Message types sent by server:
    - agent_status: Agent state change (idle/thinking/acting)
    - reasoning_step: One ReAct step (REASON/ACT/OBSERVE)
    - goal_update: Goal status changed
    - metrics_tick: Periodic platform metrics snapshot
    - alert: Safety or cost alert
    - heartbeat: Keep-alive every 30s

    Messages received from client:
    - {"type": "subscribe", "goal_id": "..."}   -  subscribe to a specific goal
    - {"type": "ping"}                           -  keep-alive ping
    """
    # --- Authentication gate -------------------------------------------------
    # Prefer Sec-WebSocket-Protocol header (not logged by access logs);
    # fall back to query parameter for compatibility.
    proto_header = ws.headers.get("sec-websocket-protocol", "")
    subprotocol = None
    for part in proto_header.split(","):
        p = part.strip()
        if p.startswith("bearer."):
            subprotocol = p
            break
    effective_token = _extract_token(ws) or token
    user_payload: dict | None = None
    if WS_AUTH_REQUIRED:
        user_payload = _verify_ws_token(effective_token)
        if user_payload is None:
            # Reject before accepting — sends HTTP 403 upgrade rejection
            await ws.close(code=4001)
            logger.warning(
                "[WS] Rejected unauthenticated connection attempt from "
                f"{ws.client.host if ws.client else 'unknown'}"
            )
            return
        logger.info(f"[WS] Authenticated connection: user={user_payload.get('sub', 'unknown')}")
    else:
        logger.debug("[WS] Auth disabled (WS_AUTH_REQUIRED=false) — accepting connection")
    # -------------------------------------------------------------------------

    await manager.connect(
        ws,
        org_id=(user_payload or {}).get("org_id") if WS_AUTH_REQUIRED else None,
        subprotocol=subprotocol,
    )
    subscribed_goal: str | None = None

    # Send welcome message
    await manager.send_to(ws, {
        "type": "connected",
        "message": "OrQuanta Agent Stream connected. Agents are active.",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    # Start metrics ticker task
    ticker_task = asyncio.create_task(_metrics_ticker(ws))

    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=60.0)
                data = json.loads(raw)
                msg_type = data.get("type", "")

                if msg_type == "ping":
                    await manager.send_to(ws, {"type": "pong", "ts": datetime.now(timezone.utc).isoformat()})

                elif msg_type == "subscribe":
                    subscribed_goal = str(data.get("goal_id", ""))[:64]  # sanitise length
                    await manager.send_to(ws, {
                        "type": "subscribed",
                        "goal_id": subscribed_goal,
                        "message": f"Subscribed to goal {subscribed_goal}",
                    })

                elif msg_type == "unsubscribe":
                    subscribed_goal = None
                    await manager.send_to(ws, {"type": "unsubscribed"})

            except asyncio.TimeoutError:
                # Send heartbeat if no message for 60s
                await manager.send_to(ws, {
                    "type": "heartbeat",
                    "clients": manager.client_count,
                    "ts": datetime.now(timezone.utc).isoformat(),
                })

    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception as exc:
        logger.error(f"WebSocket error: {exc}")
        manager.disconnect(ws)
    finally:
        ticker_task.cancel()


async def _metrics_ticker(ws: WebSocket) -> None:
    """Send periodic metrics updates to a connected client."""
    from ...agents.scheduler_agent import get_scheduler
    from ...agents.safety_governor import get_governor

    scheduler = get_scheduler()
    while True:
        try:
            await asyncio.sleep(5)
            queue = scheduler.get_queue_status()
            spend = get_governor().get_spend_summary()
            await manager.send_to(ws, {
                "type": "metrics_tick",
                "data": {
                    "active_jobs": queue.get("total_jobs", 0),
                    "queued_jobs": queue.get("queued_jobs", 0),
                    "active_instances": queue.get("active_bins", 0),
                    "daily_spend_usd": spend["daily_spend_usd"],
                    "emergency_stop": get_governor().is_stopped,
                },
                "ts": datetime.now(timezone.utc).isoformat(),
            })
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug(f"Metrics ticker error: {exc}")
            break


async def broadcast_reasoning_step(
    goal_id: str,
    agent_name: str,
    step: str,
    content: Any,
) -> None:
    """Helper: broadcast a reasoning step to all connected WebSocket clients.

    Call this from agents/orchestrator as they execute steps.
    """
    await manager.broadcast({
        "type": "reasoning_step",
        "goal_id": goal_id,
        "agent": agent_name,
        "step": step,
        "content": content,
        "ts": datetime.now(timezone.utc).isoformat(),
    })


async def broadcast_agent_status(agent_name: str, status: str) -> None:
    """Broadcast an agent status change to all connected clients."""
    await manager.broadcast({
        "type": "agent_status",
        "agent": agent_name,
        "status": status,
        "ts": datetime.now(timezone.utc).isoformat(),
    })


async def broadcast_alert(message: str, severity: str = "info") -> None:
    """Broadcast an alert to all connected clients."""
    await manager.broadcast({
        "type": "alert",
        "message": message,
        "severity": severity,
        "ts": datetime.now(timezone.utc).isoformat(),
    })


async def broadcast_to_all(message: dict[str, Any]) -> None:
    """Broadcast any JSON message to all connected WebSocket clients.

    Used by JobPipeline to push live job events (provisioning, log lines,
    completion) to every open dashboard tab. Injected via
    pipeline.set_ws_broadcaster(broadcast_to_all) at startup.
    """
    await manager.broadcast(message)
