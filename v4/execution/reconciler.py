"""
OrQuanta — Job Reconciler (Celery Beat Tasks)
==============================================
Periodic tasks that ensure consistency between DB state and actual provider state.

Runs every 60s via celery beat. Safe to run on multiple beat instances
(uses DB-level locking / idempotent updates to avoid duplicate actions).
"""
from __future__ import annotations

import json
import logging
import os
import time

logger = logging.getLogger("orquanta.execution.reconciler")

_IMPORT_PIPELINE_MOCK = os.getenv("USE_REAL_PROVIDERS", "false").lower() != "true"
PIPELINE_MOCK = _IMPORT_PIPELINE_MOCK


def _is_mock_mode() -> bool:
    if PIPELINE_MOCK != _IMPORT_PIPELINE_MOCK:
        return bool(PIPELINE_MOCK)
    if os.getenv("USE_REAL_PROVIDERS", "").lower() == "true":
        return False
    return bool(PIPELINE_MOCK)

# Lease duration for reconciler-extended heartbeats (matches worker config)
HEARTBEAT_LEASE_MINUTES = int(os.getenv("JOB_HEARTBEAT_LEASE_MINUTES", "5"))

try:
    from .celery_app import celery_app
    from .job_db import (
        list_stuck_jobs,
        update_job_status,
        append_job_event,
        get_job,
        claim_job_lease,
        update_job_heartbeat,
        _get_conn,
        PH,
        USE_PG,
    )
    _CELERY_AVAILABLE = True
except Exception as _e:
    logger.warning(f"[Reconciler] Celery not available: {_e}")
    _CELERY_AVAILABLE = False


if _CELERY_AVAILABLE:

    @celery_app.task(
        name="v4.execution.reconciler.reconcile_stuck_jobs",
        queue="orquanta.ops",
        max_retries=1,
        soft_time_limit=55,
    )
    def reconcile_stuck_jobs() -> dict:
        """
        Find jobs stuck in non-terminal states for > 30 minutes and reconcile them.

        Actions taken:
        - If the provider instance is still running: update DB to match.
        - If the provider instance is gone: mark job as failed with failure_reason.
        - If MOCK mode: auto-recover mock stuck jobs.

        Returns a summary dict for Celery result storage.
        """
        stuck = list_stuck_jobs(stuck_minutes=30)
        if not stuck:
            return {"checked": 0, "recovered": 0, "failed": 0}

        logger.warning(f"[Reconciler] Found {len(stuck)} stuck jobs")
        recovered = 0
        failed_count = 0

        for job in stuck:
            job_id = job["id"]
            status = job["status"]
            instance_id = job.get("provider_job_id", "")
            provider = job.get("provider", "runpod")
            recorded_task_id = job.get("celery_task_id", "")
            lease_gen = job.get("lease_generation") or 0

            try:
                if _is_mock_mode() or not instance_id:
                    # In mock mode, stuck jobs are auto-failed after reconcile window
                    org_id = job.get("organization_id") if job else None
                    ok = update_job_status(
                        job_id,
                        "failed",
                        failure_reason=f"Reconciler: job stuck in '{status}' for >30m (mock mode)",
                        worker_id=recorded_task_id or "reconciler",
                        expected_generation=lease_gen,
                        organization_id=org_id,
                    )
                    if ok:
                        append_job_event(
                            job_id, "reconciled_failed",
                            message=f"Reconciler marked stuck job as failed (mock mode)",
                            status="failed",
                            agent="reconciler",
                        )
                        failed_count += 1
                else:
                    # Real mode: query provider for actual instance state
                    provider_status = _query_provider_instance(provider, instance_id)

                    if provider_status == "running":
                        # Instance is still alive — job may still be running.
                        # Verify ownership (worker lease) before extending visibility.
                        job_row = get_job(job_id, organization_id=job.get("organization_id"))
                        owns_job = bool(job_row) and job_row.get("celery_task_id") == recorded_task_id

                        if owns_job and recorded_task_id:
                            # Only the owning worker may extend the lease; reconciler
                            # touches a fresh generation via claim_job_lease so a stale
                            # worker cannot renew.
                            new_gen = claim_job_lease(
                                job_id,
                                worker_id=recorded_task_id,
                                expected_generation=lease_gen,
                                lease_minutes=HEARTBEAT_LEASE_MINUTES,
                                organization_id=job.get("organization_id"),
                            )
                            if new_gen is not None:
                                recovered += 1
                                logger.info(
                                    f"[Reconciler] Job {job_id} instance still running — "
                                    f"lease extended (generation {lease_gen} -> {new_gen})"
                                )
                            else:
                                logger.warning(
                                    f"[Reconciler] Job {job_id} lease claim failed — "
                                    f"stale worker or generation mismatch"
                                )
                        else:
                            logger.warning(
                                f"[Reconciler] Job {job_id} ownership mismatch — "
                                f"celery_task_id={recorded_task_id}, no renewing worker"
                            )

                        append_job_event(
                            job_id, "reconciler_checked",
                            message=f"Reconciler: instance {instance_id} still running on {provider}",
                            status=status,
                            payload={"provider_status": "running", "ownership": bool(owns_job)},
                            agent="reconciler",
                        )

                    elif provider_status in ("terminated", "not_found", "error"):
                        # Instance gone — mark job as failed. Use claim_job_lease
                        # with fencing so only the owning worker can finalize.
                        job_row = get_job(job_id, organization_id=job.get("organization_id"))
                        owns_job = bool(job_row) and job_row.get("celery_task_id") == recorded_task_id

                        if owns_job and recorded_task_id:
                            claim_job_lease(
                                job_id,
                                worker_id=recorded_task_id,
                                expected_generation=lease_gen,
                                lease_minutes=HEARTBEAT_LEASE_MINUTES,
                                organization_id=job.get("organization_id"),
                            )

                        org_id = job.get("organization_id") if job else None
                        ok = update_job_status(
                            job_id, "failed",
                            failure_reason=f"Reconciler: instance {instance_id} not found on {provider} (status={provider_status})",
                            worker_id=recorded_task_id or "reconciler",
                            expected_generation=lease_gen,
                            organization_id=org_id,
                        )
                        if ok:
                            append_job_event(
                                job_id, "reconciled_failed",
                                message=f"Reconciler: instance gone on {provider}",
                                status="failed",
                                payload={"instance_id": instance_id, "provider_status": provider_status, "ownership": bool(owns_job)},
                                agent="reconciler",
                            )
                            failed_count += 1
                            logger.warning(f"[Reconciler] Job {job_id} marked failed — instance gone")

            except Exception as exc:
                logger.error(f"[Reconciler] Error reconciling job {job_id}: {exc}")

        logger.info(f"[Reconciler] Done: {len(stuck)} checked, {recovered} recovered, {failed_count} failed")
        return {"checked": len(stuck), "recovered": recovered, "failed": failed_count}


    @celery_app.task(
        name="v4.execution.reconciler.reconcile_deployments",
        queue="orquanta.ops",
        max_retries=0,
        soft_time_limit=120,
    )
    def reconcile_deployments_task() -> dict:
        """
        Reconcile GPU deployment records against real provider state.
        Prevents orphaned GPU instances after restarts / crashed teardowns.
        Conservative: only marks stale active deployments as failed unless
        ORPHAN_TERMINATE_ENABLED=true.
        """
        import asyncio
        try:
            from ..inference.deployment_reconciler import reconcile_deployments
            return asyncio.run(reconcile_deployments())
        except Exception as exc:
            logger.error(f"[Reconciler] reconcile_deployments failed: {exc}")
            return {"error": str(exc)}

    @celery_app.task(
        name="v4.execution.reconciler.flush_outbox",
        queue="orquanta.ops",
        max_retries=1,
        soft_time_limit=9,
    )
    def flush_outbox() -> dict:
        """
        Transactional outbox relay: publish unpublished outbox events to Celery.
        Runs every 10s. Guarantees that DB-committed job state changes are
        eventually dispatched to Celery even if the initial dispatch failed.
        """
        from .tasks import execute_gpu_job

        conn = _get_conn()
        dispatched = 0
        errors = 0
        try:
            cur = conn.cursor()
            if USE_PG:
                cur.execute(
                    """SELECT id, aggregate_id, event_type, payload
                       FROM outbox_events
                       WHERE NOT published
                       ORDER BY id ASC
                       LIMIT 50
                       FOR UPDATE SKIP LOCKED"""
                )
            else:
                cur.execute(
                    """SELECT id, aggregate_id, event_type, payload
                       FROM outbox_events
                       WHERE published = 0
                       ORDER BY id ASC
                       LIMIT 50"""
                )

            rows = cur.fetchall()
            if not rows:
                conn.close()
                return {"dispatched": 0, "errors": 0}

            for row in rows:
                d = dict(row)
                try:
                    raw_payload = d.get("payload")
                    if isinstance(raw_payload, (dict, list)):
                        # psycopg2 returns jsonb columns already deserialized.
                        payload = raw_payload
                    else:
                        payload = json.loads(raw_payload or "{}")
                    event_type = d["event_type"]

                    if event_type == "submit_job":
                        execute_gpu_job.apply_async(
                            kwargs=payload,
                            task_id=payload.get("task_id"),
                            queue="orquanta.jobs",
                        )
                    # Mark as published
                    now_str = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    if USE_PG:
                        cur.execute(
                            "UPDATE outbox_events SET published = TRUE, published_at = %s WHERE id = %s",
                            (now_str, d["id"]),
                        )
                    else:
                        cur.execute(
                            "UPDATE outbox_events SET published = 1, published_at = ? WHERE id = ?",
                            (now_str, d["id"]),
                        )
                    dispatched += 1
                except Exception as exc:
                    logger.error(f"[Outbox] Failed to dispatch event {d.get('id')}: {exc}")
                    errors += 1

            conn.commit()
        except Exception as exc:
            logger.error(f"[Outbox] flush_outbox failed: {exc}")
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            conn.close()

        return {"dispatched": dispatched, "errors": errors}


def _query_provider_instance(provider: str, instance_id: str) -> str:
    """
    Query a provider for the real-time status of an instance.
    Returns: 'running', 'terminated', 'not_found', 'error'
    """
    try:
        import asyncio
        from ..providers.provider_router import get_router
        loop = asyncio.new_event_loop()
        router = get_router()
        p = router._providers.get(provider)
        if not p:
            return "not_found"
        # Try to get instance status — provider-specific
        status = loop.run_until_complete(_async_get_instance_status(p, instance_id))
        loop.close()
        return status
    except Exception as exc:
        logger.error(f"[Reconciler] Provider query error for {provider}/{instance_id}: {exc}")
        return "error"


async def _async_get_instance_status(provider, instance_id: str) -> str:
    """Call provider-neutral status check (correctly unwrapping RunPod/Lambda dicts)."""
    try:
        # RunPod-specific pod check returns a dict {"id": ..., "desiredStatus": ...}
        if hasattr(provider, "get_pod_status"):
            raw = await provider.get_pod_status(instance_id)
            if isinstance(raw, dict):
                if raw.get("error"):
                    err_l = str(raw["error"]).lower()
                    return "not_found" if ("not found" in err_l or "404" in err_l) else "error"
                desired = str(raw.get("desiredStatus") or raw.get("status") or "").upper()
                if desired in ("RUNNING", "CREATED", "STARTING"):
                    return "running"
                if desired in ("EXITED", "TERMINATED", "DEAD", "STOPPED"):
                    return "terminated"
                return "not_found" if desired in ("", "UNKNOWN") else "terminated"
            status = str(raw or "").lower()
            return "running" if status == "running" else "terminated"

        # Provider-neutral get_instance_status (BaseGPUProvider / Lambda / AWS / GCP / Azure / CoreWeave)
        if hasattr(provider, "get_instance_status"):
            raw = await provider.get_instance_status(instance_id)
            if isinstance(raw, dict):
                st = str(raw.get("status") or raw.get("desiredStatus") or "unknown").lower()
            else:
                st = str(raw or "unknown").lower()
            if st in ("running", "active", "pending", "booting"):
                return "running"
            if st in ("terminated", "not_found", "exited", "dead", "stopped", "deleted"):
                return st if st in ("terminated", "not_found") else "terminated"
            return st if st in ("unknown", "error") else "not_found"

        return "not_found"
    except Exception:
        return "error"
