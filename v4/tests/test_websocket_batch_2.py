"""
OrQuanta Batch 2D — WebSocket Streaming Tests

Tests the WebSocket agent streaming layer:
- ConnectionManager: connect/disconnect, broadcast with tenant isolation, send_to, client_count
- broadcast_reasoning_step, broadcast_agent_status, broadcast_alert, broadcast_to_all helpers
- Message types: agent_status, reasoning_step, alert
- Tenant isolation in broadcast (org_id filtering)

NO real WebSocket server. Tests ConnectionManager logic directly with mock WebSocket objects.
"""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from v4.api.websocket.agent_stream import (
    ConnectionManager,
    manager,
    broadcast_reasoning_step,
    broadcast_agent_status,
    broadcast_alert,
    broadcast_to_all,
)


# ---------------------------------------------------------------------------
# Mock WebSocket helper
# ---------------------------------------------------------------------------

class MockWebSocket:
    """A minimal mock WebSocket that records sent text messages."""

    def __init__(self, client_host="127.0.0.1"):
        self.client = MagicMock()
        self.client.host = client_host
        self.sent: list[str] = []
        self.accepted = False
        self.closed = False
        self.close_code = None

    async def accept(self):
        self.accepted = True

    async def send_text(self, data: str):
        self.sent.append(data)

    async def close(self, code: int = 1000):
        self.closed = True
        self.close_code = code

    def last_message(self) -> dict | None:
        if not self.sent:
            return None
        return json.loads(self.sent[-1])

    def all_messages(self) -> list[dict]:
        return [json.loads(s) for s in self.sent]


# ---------------------------------------------------------------------------
# ConnectionManager
# ---------------------------------------------------------------------------

def test_manager_starts_empty():
    """A fresh ConnectionManager has no connections."""
    m = ConnectionManager()
    assert m.client_count == 0


@pytest.mark.asyncio
async def test_manager_connect_accepts_and_tracks():
    """connect() accepts the WebSocket and tracks it with org_id."""
    m = ConnectionManager()
    ws = MockWebSocket()
    await m.connect(ws, org_id="org-1")
    assert ws.accepted is True
    assert m.client_count == 1


@pytest.mark.asyncio
async def test_manager_connect_without_org():
    """connect() works with org_id=None (platform-wide client)."""
    m = ConnectionManager()
    ws = MockWebSocket()
    await m.connect(ws, org_id=None)
    assert m.client_count == 1


@pytest.mark.asyncio
async def test_manager_disconnect_removes():
    """disconnect() removes a WebSocket from tracking."""
    m = ConnectionManager()
    ws = MockWebSocket()
    await m.connect(ws, org_id="org-1")
    assert m.client_count == 1
    m.disconnect(ws)
    assert m.client_count == 0


@pytest.mark.asyncio
async def test_manager_broadcast_to_all_clients():
    """broadcast() with no organization_id delivers to every connected client."""
    m = ConnectionManager()
    ws1 = MockWebSocket()
    ws2 = MockWebSocket()
    await m.connect(ws1, org_id="org-1")
    await m.connect(ws2, org_id="org-2")

    await m.broadcast({
        "type": "agent_status",
        "agent": "planner",
        "status": "thinking",
    })

    assert len(ws1.all_messages()) == 1
    assert len(ws2.all_messages()) == 1
    assert ws1.last_message()["type"] == "agent_status"
    assert ws2.last_message()["type"] == "agent_status"


@pytest.mark.asyncio
async def test_manager_broadcast_tenant_isolation():
    """broadcast() with organization_id delivers only to matching org clients."""
    m = ConnectionManager()
    ws_a = MockWebSocket()
    ws_b = MockWebSocket()
    ws_c = MockWebSocket()
    await m.connect(ws_a, org_id="org-a")
    await m.connect(ws_b, org_id="org-b")
    await m.connect(ws_c, org_id=None)  # platform-wide, no org

    await m.broadcast({
        "type": "goal_update",
        "goal_id": "goal-1",
        "organization_id": "org-a",
        "status": "completed",
    })

    assert len(ws_a.all_messages()) == 1
    assert ws_a.last_message()["organization_id"] == "org-a"
    assert len(ws_b.all_messages()) == 0
    assert len(ws_c.all_messages()) == 0


@pytest.mark.asyncio
async def test_manager_send_to_specific_client():
    """send_to() delivers to a specific WebSocket."""
    m = ConnectionManager()
    ws = MockWebSocket()
    await m.connect(ws, org_id="org-1")

    await m.send_to(ws, {"type": "ping_response", "ts": "2026-01-01T00:00:00Z"})

    assert len(ws.all_messages()) == 1
    assert ws.last_message()["type"] == "ping_response"


@pytest.mark.asyncio
async def test_manager_disconnect_on_send_error():
    """send_to() disconnects a client that raises on send."""
    m = ConnectionManager()
    ws = MockWebSocket()
    await m.connect(ws, org_id="org-1")

    # Make send_text raise
    async def boom(data):
        raise OSError("connection lost")
    ws.send_text = boom

    await m.send_to(ws, {"type": "test"})
    assert m.client_count == 0


# ---------------------------------------------------------------------------
# Broadcast helper functions
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_broadcast_reasoning_step(monkeypatch):
    """broadcast_reasoning_step sends a reasoning_step message via manager.broadcast."""
    captured: dict | None = None

    async def fake_broadcast(message):
        nonlocal captured
        captured = message

    monkeypatch.setattr(manager, "broadcast", fake_broadcast)

    await broadcast_reasoning_step(
        goal_id="goal-1",
        agent_name="planner",
        step="REASON",
        content="I need to check the GPU inventory.",
    )

    assert captured is not None
    assert captured["type"] == "reasoning_step"
    assert captured["goal_id"] == "goal-1"
    assert captured["agent"] == "planner"
    assert captured["step"] == "REASON"
    assert captured["content"] == "I need to check the GPU inventory."
    assert "ts" in captured


@pytest.mark.asyncio
async def test_broadcast_agent_status(monkeypatch):
    """broadcast_agent_status sends an agent_status message via manager.broadcast."""
    captured: dict | None = None

    async def fake_broadcast(message):
        nonlocal captured
        captured = message

    monkeypatch.setattr(manager, "broadcast", fake_broadcast)

    await broadcast_agent_status(agent_name="orchestrator", status="acting")

    assert captured is not None
    assert captured["type"] == "agent_status"
    assert captured["agent"] == "orchestrator"
    assert captured["status"] == "acting"
    assert "ts" in captured


@pytest.mark.asyncio
async def test_broadcast_alert(monkeypatch):
    """broadcast_alert sends an alert message via manager.broadcast."""
    captured: dict | None = None

    async def fake_broadcast(message):
        nonlocal captured
        captured = message

    monkeypatch.setattr(manager, "broadcast", fake_broadcast)

    await broadcast_alert(message="GPU budget near limit", severity="warning")

    assert captured is not None
    assert captured["type"] == "alert"
    assert captured["message"] == "GPU budget near limit"
    assert captured["severity"] == "warning"
    assert "ts" in captured


@pytest.mark.asyncio
async def test_broadcast_to_all(monkeypatch):
    """broadcast_to_all forwards any message dict to manager.broadcast."""
    captured: dict | None = None

    async def fake_broadcast(message):
        nonlocal captured
        captured = message

    monkeypatch.setattr(manager, "broadcast", fake_broadcast)

    msg = {"type": "job_event", "job_id": "job-123", "status": "completed"}
    await broadcast_to_all(msg)

    assert captured == msg


# ---------------------------------------------------------------------------
# Module-level manager singleton
# ---------------------------------------------------------------------------

def test_manager_is_singleton():
    """The module-level `manager` is a shared ConnectionManager instance."""
    from v4.api.websocket.agent_stream import manager as m1
    from v4.api.websocket.agent_stream import manager as m2
    assert m1 is m2
    assert isinstance(m1, ConnectionManager)
