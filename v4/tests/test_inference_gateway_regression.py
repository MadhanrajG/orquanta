"""
OrQuanta — Inference Gateway Regression Tests
==============================================

Locks in the provider-discovery fix in ``gateway.list_provider_models()``.

Previously the function created a brand-new event loop and called
``run_until_complete`` on it. When invoked from the async ``/v1/models``
request path (a loop already running), that raised
"Cannot run the event loop while another loop is running", the adapter
coroutine was never awaited (RuntimeWarning), and discovery silently
returned an empty list — so provider-registered models never appeared.

The fix runs the coroutine on a dedicated thread when a loop is already
running, so discovery works in both sync and async contexts.
"""

from __future__ import annotations

import asyncio
import os
import sys
import warnings

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def test_list_provider_models_sync():
    from v4.inference.gateway import list_provider_models

    models = list_provider_models()
    assert isinstance(models, list)
    assert len(models) > 0, "provider discovery returned no models"
    providers = {m["provider_id"] for m in models}
    assert "groq" in providers, "curated Groq models missing from discovery"


def test_list_provider_models_async_no_leak():
    """Discovery works from a running loop without leaking coroutines."""
    from v4.inference.gateway import list_provider_models

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)

        async def _call():
            return list_provider_models()

        models = asyncio.run(_call())

    assert len(models) > 0, "async provider discovery returned no models"


def test_sync_and_async_discovery_match():
    from v4.inference.gateway import list_provider_models

    async def _call():
        return list_provider_models()

    sync_models = {m["model_id"] for m in list_provider_models()}
    async_models = {m["model_id"] for m in asyncio.run(_call())}
    assert sync_models == async_models