"""
OrQuanta — Vero Agent-Report Honesty Regression Tests
=====================================================

Locks in the fix for fabricated operational data in
``v4/api/routers/vero.py::vero_agent_report``. When the Vero oversight loop
is not yet running, the endpoint previously returned hardcoded "healthy"
agents with fixed 0.92 KPI scores — a violation of the "no hard-coded
operational metrics / simulated production status" rule. It now returns an
honest ``initializing`` state with ``null`` scores so the UI renders an
unavailable state instead of fake health.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


@pytest.mark.asyncio
async def test_agent_report_never_fabricates_health_when_vero_down():
    """When Vero is unavailable the report must be honest, never 'healthy'/0.92."""
    import v4.api.routers.vero as vero

    # Force the "Vero not running" branch regardless of local environment.
    def _boom():
        raise RuntimeError("vero not running")

    import v4.agents.vero_agent as va

    original = getattr(va, "get_vero", None)
    va.get_vero = _boom  # type: ignore[attr-defined]
    try:
        report = await vero.vero_agent_report(user={"sub": "u1", "role": "member"})
    finally:
        if original is not None:
            va.get_vero = original  # type: ignore[attr-defined]

    assert report["status"] == "initializing"
    assert report["agents"], "expected agent placeholders to render"
    for agent in report["agents"]:
        assert agent["status"] == "initializing"
        assert agent["overall_score"] is None
        assert all(v is None for v in agent["kpis"].values())
        # No fabricated health markers anywhere.
        assert agent["status"] != "healthy"
        assert agent["overall_score"] != 0.92