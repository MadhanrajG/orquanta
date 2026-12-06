# Copyright 2026 OrQuanta — Apache License 2.0
"""Deployment readiness orchestration (provider-agnostic).

After the durable deploy job provisions an instance and starts the engine, the
DeploymentRecord must be advanced: persist the backing ``instance_id``, poll the
inference/health endpoint, and transition the record to ``ready`` (or ``failed``
on timeout). This module contains that logic with all I/O injected so it is
fully unit-testable without a live provider or network.

Nothing here creates paid resources; it only observes an already-provisioned
deployment and updates its record. The network/DB pass is opt-in via
``DEPLOY_PROVISION_ENABLED=true`` so dev/demo/CI never make outbound calls.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

logger = logging.getLogger("orquanta.inference.deployment_provisioner")

PROVISION_ENABLED = os.getenv("DEPLOY_PROVISION_ENABLED", "false").lower() == "true"

_TERMINAL = ("stopped", "failed", "ready")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _maybe_await(value: Any) -> Any:
    if asyncio.iscoroutine(value):
        return await value
    return value


async def poll_health(
    url: str,
    *,
    timeout_s: float = 600.0,
    interval_s: float = 10.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    get: Optional[Callable[[str], Awaitable[Any]]] = None,
) -> bool:
    """Poll ``url`` until it returns a 2xx status or ``timeout_s`` elapses.

    ``get`` must be an async callable returning an object with a ``status`` int
    attribute (e.g. httpx/requests-like). When ``get`` is None, readiness is
    treated as unknown and this returns False (no network performed).
    """
    if not url or get is None:
        return False
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        try:
            res = await get(url)
            status = int(getattr(res, "status", 0) or 0)
            if 200 <= status < 300:
                return True
        except Exception as exc:  # noqa: BLE001 — transient poll errors are expected
            logger.debug("[deploy-provisioner] health poll error %s: %s", url, exc)
        await sleep(interval_s)
    return False


def _persist(
    deployment_id: str,
    status: str,
    *,
    instance_id: Optional[str] = None,
    failure_reason: Optional[str] = None,
) -> None:
    """Persist instance_id + status to the deployment store (best-effort)."""
    if not deployment_id:
        return
    try:
        from . import deployment_store
        deployment_store.ensure_table()
        deployment_store.set_status(
            deployment_id, status, instance_id=instance_id, failure_reason=failure_reason
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("[deploy-provisioner] store persist skipped: %s", exc)


async def advance_deployment(
    record: Any,
    *,
    instance_id: Optional[str] = None,
    endpoint: Optional[str] = None,
    timeout_s: float = 600.0,
    interval_s: float = 10.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    get: Optional[Callable[[str], Awaitable[Any]]] = None,
) -> dict[str, Any]:
    """Advance a single deployment record toward readiness.

    - Mock deployments are never touched.
    - Terminal/ready records are returned unchanged.
    - Persists ``instance_id`` when discovered.
    - Polls ``endpoint`` (record's inference/health endpoint or the provided one)
      and transitions to ``ready`` on success or ``failed`` on timeout.

    Returns a summary dict describing the action taken.
    """
    dep_id = getattr(record, "deployment_id", None) or ""
    if not getattr(record, "is_real", False):
        return {"deployment_id": dep_id, "skipped": "mock"}
    if getattr(record, "status", "") in _TERMINAL:
        return {"deployment_id": dep_id, "skipped": "terminal", "status": record.status}

    resolved_instance = instance_id or getattr(record, "instance_id", None)
    if resolved_instance and resolved_instance != getattr(record, "instance_id", None):
        try:
            record.instance_id = resolved_instance
        except Exception:
            pass
        _persist(dep_id, getattr(record, "status", "provisioning"), instance_id=resolved_instance)

    url = endpoint or getattr(record, "inference_endpoint", None) or getattr(record, "health_endpoint", None)
    if not url:
        return {"deployment_id": dep_id, "skipped": "no_endpoint", "status": getattr(record, "status", "")}
    if get is None:
        # No health probe available — never fabricate a failure.
        return {"deployment_id": dep_id, "skipped": "no_probe", "status": getattr(record, "status", "")}

    ok = await poll_health(url, timeout_s=timeout_s, interval_s=interval_s, sleep=sleep, get=get)
    new_status = "ready" if ok else "failed"
    reason = None if ok else f"health check timed out after {timeout_s}s"
    try:
        record.status = new_status
        if ok:
            record.ready_at = _now()
        else:
            record.failure_reason = reason
    except Exception:
        pass
    _persist(dep_id, new_status, instance_id=resolved_instance, failure_reason=reason)
    logger.info("[deploy-provisioner] deployment %s -> %s", dep_id, new_status)
    return {
        "deployment_id": dep_id,
        "status": new_status,
        "instance_id": resolved_instance,
        "reason": reason,
    }


async def run_provisioning_pass(
    *,
    timeout_s: float = 600.0,
    interval_s: float = 10.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    get: Optional[Callable[[str], Awaitable[Any]]] = None,
) -> dict[str, Any]:
    """Advance all real, non-terminal deployments. Never raises.

    Gated by ``DEPLOY_PROVISION_ENABLED`` for the outbound/DB side effects so it
    is a no-op in dev/demo/CI unless explicitly enabled.
    """
    summary = {"advanced": 0, "ready": 0, "failed": 0, "skipped": 0, "errors": 0}
    if not PROVISION_ENABLED:
        summary["skipped"] = "disabled"
        return summary

    from . import deployment_store, vllm_adapter

    try:
        records = deployment_store.load_all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[deploy-provisioner] load failed: %s", exc)
        return summary

    for dep in records:
        if not dep.get("is_real") or dep.get("status") in _TERMINAL:
            summary["skipped"] += 1
            continue
        rec = vllm_adapter._DEPLOYMENTS.get(dep.get("deployment_id"))
        if rec is None:
            summary["skipped"] += 1
            continue
        try:
            result = await advance_deployment(
                rec, timeout_s=timeout_s, interval_s=interval_s, sleep=sleep, get=get
            )
            summary["advanced"] += 1
            if result.get("status") == "ready":
                summary["ready"] += 1
            elif result.get("status") == "failed":
                summary["failed"] += 1
        except Exception as exc:  # noqa: BLE001
            summary["errors"] += 1
            logger.warning("[deploy-provisioner] advance %s failed: %s", dep.get("deployment_id"), exc)

    return summary