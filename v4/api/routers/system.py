"""
OrQuanta System Capabilities & Dependency Diagnostics Router
============================================================
Exposes real runtime capabilities, local GPU/CPU detection, local inference
engine discovery (Ollama / OpenAI-compatible local server / HF cache),
remote provider configuration state, and infrastructure dependency health.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends

from ..middleware.auth import get_current_user
from ...system.capabilities import get_system_capabilities, probe_dependencies_fast

router = APIRouter(prefix="/api/v1/system", tags=["System"])


@router.get("/capabilities", summary="Inspect real local/remote AI & GPU capabilities")
async def system_capabilities(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return live offline/online capability discovery without blocking the event loop."""
    return await asyncio.to_thread(get_system_capabilities)


@router.get("/dependencies", summary="Fast infrastructure dependency diagnostics")
async def system_dependencies(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Inspect real database, Redis, and Celery worker availability."""
    return await asyncio.to_thread(probe_dependencies_fast)
