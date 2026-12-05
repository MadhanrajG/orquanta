"""
OrQuanta — Router Auth-Stub Regression Tests
=============================================

Locks in the removal of hardcoded auth stubs that collapsed every caller into a
shared ``tenant_id="default"`` (an authentication bypass / tenant-isolation
failure). Affected routers now delegate to the real JWT dependency and map
org_id -> tenant_id, sub -> user_id:

  - v4/api/routers/trust_centre.py
  - v4/api/routers/benchmark.py
  - v4/api/routers/deployment_wizard.py

The same routers also had prefix-less ``from inference.`` / ``from security.``
imports that raised ModuleNotFoundError at runtime; those are fixed too and the
routers must import cleanly.
"""

from __future__ import annotations

import inspect
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


ROUTERS = [
    ("v4.api.routers.trust_centre", "trust_router"),
    ("v4.api.routers.benchmark", "bench_router"),
    ("v4.api.routers.deployment_wizard", "wizard_router"),
]


@pytest.mark.parametrize("module_name,router_attr", ROUTERS)
def test_router_imports_and_auth_is_real(module_name, router_attr):
    """Each router imports cleanly and its auth dependency is a real coroutine."""
    mod = __import__(module_name, fromlist=[router_attr])
    router = getattr(mod, router_attr)
    assert router is not None
    assert len(router.routes) > 0

    auth = getattr(mod, "_get_current_user")
    assert inspect.iscoroutinefunction(auth), f"{module_name}._get_current_user must be async (real JWT)"


@pytest.mark.asyncio
async def test_benchmark_auth_maps_identity(monkeypatch):
    import v4.api.routers.benchmark as bench

    async def _fake_real():
        return {"sub": "u-1", "org_id": "org-9", "role": "admin", "email": "x@y.z"}

    monkeypatch.setattr(bench, "_real_get_current_user", _fake_real)
    ident = await bench._get_current_user(current_user=await _fake_real())
    assert ident["user_id"] == "u-1"
    assert ident["tenant_id"] == "org-9"
    assert ident["tenant_id"] != "default"


@pytest.mark.asyncio
async def test_wizard_auth_maps_identity(monkeypatch):
    import v4.api.routers.deployment_wizard as wiz

    async def _fake_real():
        return {"sub": "u-2", "org_id": "org-7", "role": "user", "email": "a@b.c"}

    monkeypatch.setattr(wiz, "_real_get_current_user", _fake_real)
    ident = await wiz._get_current_user(current_user=await _fake_real())
    assert ident["user_id"] == "u-2"
    assert ident["tenant_id"] == "org-7"
    assert ident["tenant_id"] != "default"