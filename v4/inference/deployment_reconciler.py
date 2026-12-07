# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Deployment Reconciler (Orphan GPU Prevention)
=======================================================
After an API restart, restored deployment records (P0-4) are reconciled against
the real provider state so that GPU instances are never silently orphaned and
left billing (audit findings M-002 / P0-5).

Two passes, both conservative and best-effort (never raise):

  Pass 1 — Active deployments whose backing instance is GONE are marked FAILED
           (the GPU is no longer running; the record was stale).

  Pass 2 — (opt-in, ORPHAN_TERMINATE_ENABLED=true) Deployments already marked
           STOPPED/FAILED whose instance is STILL running are terminated, so a
           crashed teardown cannot keep a billable GPU alive. Disabled by
           default — enabling it lets OrQuanta destroy cloud resources.

Mock deployments (is_real=false) are always skipped, so dev/demo runs are
never affected and no network calls are made.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

logger = logging.getLogger("orquanta.inference.deployment_reconciler")

# Default OFF: do not auto-destroy cloud resources unless explicitly enabled.
TERMINATE_ORPHANS = os.getenv("ORPHAN_TERMINATE_ENABLED", "false").lower() == "true"

_ACTIVE_STATUSES = ("pending", "provisioning", "starting", "ready")
_TERMINAL_STATUSES = ("stopped", "failed")


async def _instance_status(provider: Any, instance_id: str) -> str:
    """Return 'running' | 'terminated' | 'unknown' | 'error' for an instance."""
    try:
        if hasattr(provider, "get_pod_status"):
            raw = await provider.get_pod_status(instance_id)
            if isinstance(raw, dict):
                if raw.get("error"):
                    err_l = str(raw["error"]).lower()
                    return "terminated" if ("not found" in err_l or "404" in err_l) else "error"
                desired = str(raw.get("desiredStatus") or raw.get("status") or "").upper()
                if desired in ("RUNNING", "CREATED", "STARTING"):
                    return "running"
                if desired in ("EXITED", "TERMINATED", "DEAD", "STOPPED"):
                    return "terminated"
                return "unknown"
            status = str(raw or "").upper()
            if status in ("RUNNING", "CREATED", "STARTING"):
                return "running"
            if status in ("EXITED", "TERMINATED", "DEAD", "STOPPED", ""):
                return "terminated"
            return "unknown"
        if hasattr(provider, "get_instance_status"):
            raw = await provider.get_instance_status(instance_id)
            st = str(raw.get("status") or raw.get("desiredStatus") or "unknown").lower() if isinstance(raw, dict) else str(raw or "unknown").lower()
            if st in ("running", "active", "pending", "booting"):
                return "running"
            if st in ("terminated", "not_found", "exited", "dead", "stopped", "deleted"):
                return "terminated"
            return st if st in ("unknown", "error") else "unknown"
        # Generic providers without status lookup: unknown (no action).
        return "unknown"
    except Exception as exc:
        logger.warning("[deploy-reconciler] status check failed %s: %s", instance_id, exc)
        return "error"


async def _terminate_instance(provider: Any, instance_id: str) -> bool:
    """Attempt to terminate an instance and verify termination via provider API."""
    for method_name in ("terminate_instance", "delete_pod", "destroy_instance", "terminate"):
        fn = getattr(provider, method_name, None)
        if fn is None:
            continue
        try:
            res = fn(instance_id)
            if asyncio.iscoroutine(res):
                await res
            if hasattr(provider, "verify_terminated"):
                ver = await provider.verify_terminated(instance_id, attempts=2, interval_s=0.3)
                logger.warning("[deploy-reconciler] Terminated orphan instance %s (verified=%s)", instance_id, ver.get("verified"))
                return bool(ver.get("verified"))
            logger.warning("[deploy-reconciler] Terminated orphan instance %s", instance_id)
            return True
        except Exception as exc:
            logger.warning("[deploy-reconciler] %s(%s) failed: %s", method_name, instance_id, exc)
    return False


def _update_cache(deployment_id: str, new_status: str, failure_reason: Optional[str] = None) -> None:
    """Keep the in-process `_DEPLOYMENTS` cache in sync with the DB update."""
    try:
        from . import vllm_adapter
        rec = vllm_adapter._DEPLOYMENTS.get(deployment_id)
        if rec is not None:
            rec.status = new_status
            if failure_reason:
                rec.failure_reason = failure_reason
    except Exception:
        pass


async def reconcile_deployments(terminate: Optional[bool] = None) -> dict[str, Any]:
    """
    Reconcile restored deployment records against real provider state.

    Returns a summary dict. Never raises — all errors are logged and counted.
    """
    if terminate is None:
        terminate = TERMINATE_ORPHANS

    summary = {
        "checked": 0,
        "failed_gone": 0,
        "terminated_orphans": 0,
        "skipped_mock": 0,
        "errors": 0,
    }

    from . import deployment_store

    try:
        records = deployment_store.load_all()
    except Exception as exc:
        logger.warning("[deploy-reconciler] load failed: %s", exc)
        return summary

    if not records:
        return summary

    # Resolve the provider router once (best-effort; absent in dev/mock).
    router = None
    try:
        from ..providers.provider_router import get_router
        router = get_router()
    except Exception as exc:
        logger.info("[deploy-reconciler] provider router unavailable (%s) — skipping.", exc)

    for dep in records:
        status = dep.get("status")
        deployment_id = dep.get("deployment_id")
        instance_id = dep.get("instance_id")

        # Never touch mock deployments.
        if not dep.get("is_real"):
            summary["skipped_mock"] += 1
            continue

        if not instance_id:
            continue

        # ── Pass 1: active deployment, verify instance still exists ──────────
        if status in _ACTIVE_STATUSES:
            summary["checked"] += 1
            if router is None:
                continue
            provider = router._providers.get(dep.get("provider", ""))
            inst_status = await _instance_status(provider, instance_id) if provider else "error"
            if inst_status == "terminated":
                deployment_store.set_status(
                    deployment_id, "failed",
                    failure_reason="reconcile: backing instance no longer exists",
                )
                _update_cache(deployment_id, "failed", "backing instance no longer exists")
                summary["failed_gone"] += 1
                logger.warning(
                    "[deploy-reconciler] deployment %s marked failed — instance %s gone",
                    deployment_id, instance_id,
                )
            elif inst_status == "running":
                logger.info(
                    "[deploy-reconciler] deployment %s still running on %s (ok)",
                    deployment_id, instance_id,
                )
            # unknown/error -> no destructive action

        # ── Pass 2 (opt-in): terminal deployment, terminate lingering instance ─
        elif terminate and status in _TERMINAL_STATUSES and router is not None:
            provider = router._providers.get(dep.get("provider", ""))
            if provider is None:
                continue
            inst_status = await _instance_status(provider, instance_id)
            if inst_status == "running":
                if await _terminate_instance(provider, instance_id):
                    summary["terminated_orphans"] += 1

    if summary["checked"] or summary["failed_gone"] or summary["terminated_orphans"]:
        logger.info("[deploy-reconciler] done: %s", summary)
    return summary


def run_startup_reconcile() -> dict[str, Any]:
    """Synchronous entry point for startup (safe when no event loop is running)."""
    try:
        result = asyncio.run(reconcile_deployments())
        # Advance real deployments toward readiness (opt-in; no outbound calls
        # unless DEPLOY_PROVISION_ENABLED=true and a probe is wired).
        try:
            from .deployment_provisioner import run_provisioning_pass
            result["provisioning"] = asyncio.run(run_provisioning_pass())
        except Exception as exc:  # noqa: BLE001
            logger.info("[deploy-reconciler] provisioning pass skipped: %s", exc)
        return result
    except RuntimeError:
        # An event loop is already running in this thread — schedule instead.
        loop = asyncio.get_event_loop()
        loop.create_task(reconcile_deployments())
        return {"scheduled": True}
    except Exception as exc:
        logger.warning("[deploy-reconciler] startup reconcile failed: %s", exc)
        return {"error": str(exc)}