"""
OrQuanta — Trust Centre Router Regression Tests
================================================

Locks in two fixes that were previously broken at runtime and untested:

1. Import-path defect: every endpoint in ``trust_centre.py`` lazily imported
   ``from security.<module> ...`` (no ``v4.`` prefix). That resolved to an
   unrelated top-level ``security`` module (or failed outright), so all 37
   Trust Centre routes raised ModuleNotFoundError when called. The imports now
   use ``from v4.security.<module> ...``.

2. Auth-bypass defect: ``_get_current_user`` was a hardcoded stub returning a
   shared ``tenant_id="default"`` for every caller, collapsing organisation
   isolation. It now delegates to the real JWT dependency and maps the
   authenticated identity (org_id -> tenant_id).

These tests are deliberately lightweight: they assert the router imports, that
the governance engine is reachable through the real ``v4.security`` path, and
that the auth dependency enforces a real identity rather than a constant.
"""

from __future__ import annotations

import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def test_trust_router_imports_and_has_routes():
    """The Trust Centre router imports cleanly and exposes its routes."""
    from v4.api.routers.trust_centre import trust_router

    assert trust_router is not None
    assert len(trust_router.routes) >= 30, "Trust Centre routes missing"


def test_governance_engine_importable_from_v4_security():
    """governance_approvals resolves via the v4.security package path."""
    from v4.security.governance_approvals import get_governance_engine

    engine = get_governance_engine()
    assert engine is not None
    policies = engine.list_policies()
    assert isinstance(policies, list)
    assert any(p["policy_id"] == "gov-gpu-spend-high" for p in policies)


def test_governance_evaluate_creates_approval_for_high_spend():
    """A high-cost GPU provision requires approval (end-to-end via engine)."""
    from v4.security.governance_approvals import get_governance_engine

    result = get_governance_engine().evaluate(
        actor_id="user-1",
        tenant_id="org-A",
        operation_type="gpu_provision",
        resource_id="job-x",
        resource_type="gpu",
        context={"estimated_cost_usd": 250.0, "risk_level": "HIGH"},
    )
    assert result.requires_approval is True
    assert result.approval_request_id is not None


def test_mcp_tool_security_importable_from_v4_security():
    """mcp_tool_security resolves via the v4.security package path."""
    from v4.security.mcp_tool_security import get_mcp_registry

    assert get_mcp_registry() is not None


@pytest.mark.asyncio
async def test_auth_dependency_requires_real_identity(monkeypatch):
    """_get_current_user maps a real JWT identity to the tenant contract.

    It must NOT return the old hardcoded shared 'default' tenant.
    """
    import v4.api.routers.trust_centre as tc

    async def _fake_real():
        return {"sub": "user-42", "org_id": "org-Z", "role": "admin", "email": "a@b.c"}

    monkeypatch.setattr(tc, "_real_get_current_user", _fake_real)
    identity = await tc._get_current_user(current_user=await _fake_real())
    assert identity["user_id"] == "user-42"
    assert identity["tenant_id"] == "org-Z"
    assert identity["role"] == "admin"
    assert identity["tenant_id"] != "default"