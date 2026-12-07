"""
OrQuanta — Celery GPU Job Tasks
================================
Async GPU job execution via Celery workers.

CRITICAL SAFETY RULE: Never execute a GPU workload twice.
- Idempotency is enforced at job_db.create_job via the idempotency_key column.
- Before provisioning, we check the job status is still 'queued'.
- Retries use exponential backoff with jitter and only retry on transient errors.
- Billable GPU provisioning is NOT retried on the same job_id once instance_id is set.
"""
from __future__ import annotations

import logging
import os
import random
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from celery import Task
from celery.exceptions import SoftTimeLimitExceeded

from .celery_app import celery_app
from .job_db import (
    append_job_event,
    claim_job_lease,
    get_job,
    get_job_raw,
    increment_lease_generation,
    update_job_heartbeat,
    update_job_status,
    write_audit_entry,
)

logger = logging.getLogger("orquanta.execution.tasks")

_IMPORT_PIPELINE_MOCK = os.getenv("USE_REAL_PROVIDERS", "false").lower() != "true"
PIPELINE_MOCK = _IMPORT_PIPELINE_MOCK


def _is_mock_mode(provider_preference: str | None = None) -> bool:
    """Determine at runtime whether simulated cloud execution is active.

    Respects both dynamic USE_REAL_PROVIDERS env overrides and legacy
    module-level ``tasks.PIPELINE_MOCK`` overrides in tests.
    """
    if (provider_preference or "").lower() == "local":
        return False
    if PIPELINE_MOCK != _IMPORT_PIPELINE_MOCK:
        return bool(PIPELINE_MOCK)
    if os.getenv("USE_REAL_PROVIDERS", "").lower() == "true":
        return False
    return bool(PIPELINE_MOCK)

# Worker heartbeat configuration
HEARTBEAT_LEASE_MINUTES = int(os.getenv("JOB_HEARTBEAT_LEASE_MINUTES", "5"))
HEARTBEAT_INTERVAL_S = int(os.getenv("JOB_HEARTBEAT_INTERVAL_S", "30"))


def _push_dlq_record(job_id: str, task_id: str, exc: str) -> None:
    """Push permanently failed task metadata to Redis dead-letter list (non-fatal)."""
    redis_url = os.getenv("REDIS_URL", "")
    if not redis_url:
        return
    try:
        import json as _json
        from datetime import datetime as _dt, timezone as _tz
        import redis as _redis

        client = _redis.Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)
        payload = _json.dumps({
            "job_id": job_id,
            "task_id": task_id,
            "error": str(exc)[:500],
            "failed_at": _dt.now(_tz.utc).isoformat(),
            "queue": "orquanta.dlq",
        })
        client.lpush("orquanta:dlq", payload)
        client.ltrim("orquanta:dlq", 0, 999)
    except Exception as dlq_exc:
        logger.debug(f"[Task] Redis DLQ push skipped: {dlq_exc}")


# ---------------------------------------------------------------------------
# Base task class with structured logging
# ---------------------------------------------------------------------------

class JobTask(Task):
    abstract = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        job_id = kwargs.get("job_id") or (args[0] if args else "unknown")
        logger.error(f"[Task] FAILED job={job_id} task={task_id} exc={exc}")
        try:
            job = get_job_raw(job_id)
            org_id = job.get("organization_id") if job else None
            lease_gen = job.get("lease_generation") or 0 if job else None
            recorded_task_id = job.get("celery_task_id") if job else None
            update_job_status(
                job_id,
                "failed",
                failure_reason=f"Worker task failure: {exc}",
                worker_id=task_id,
                expected_generation=lease_gen,
                organization_id=org_id,
            )
            append_job_event(
                job_id,
                event_type="task_failed",
                status="failed",
                message=f"Celery task failed: {exc}",
                agent="celery_worker",
            )
            append_job_event(
                job_id,
                event_type="dead_letter",
                status="failed",
                message=f"Moved to dead-letter log after Celery exhaustion: {exc}",
                agent="celery_worker",
                payload={"celery_task_id": task_id, "queue": "orquanta.dlq"},
            )
            _push_dlq_record(job_id=job_id, task_id=task_id, exc=str(exc))
            write_audit_entry(
                organization_id=org_id,
                job_id=job_id,
                agent_name="celery_worker",
                action="execute_gpu_job_failed",
                reasoning=f"Celery task {task_id} failed permanently: {exc}",
                payload={"task_id": task_id, "error": str(exc)},
                outcome="error",
                safety_approved=True,
            )
        except Exception as inner:
            logger.error(f"[Task] Failed to persist failure for job {job_id}: {inner}")

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        job_id = kwargs.get("job_id") or (args[0] if args else "unknown")
        retry_num = self.request.retries
        logger.warning(f"[Task] RETRY {retry_num} job={job_id} task={task_id} exc={exc}")
        try:
            job = get_job_raw(job_id)
            org_id = job.get("organization_id") if job else None
            lease_gen = job.get("lease_generation") or 0 if job else None
            append_job_event(
                job_id,
                event_type="task_retry",
                message=f"Retry {retry_num}: {exc}",
                payload={"retry": retry_num},
                agent="celery_worker",
            )
            write_audit_entry(
                organization_id=org_id,
                job_id=job_id,
                agent_name="celery_worker",
                action="execute_gpu_job_retry",
                reasoning=f"Retrying task {task_id} attempt {retry_num}: {exc}",
                payload={"task_id": task_id, "retry": retry_num},
                outcome="retrying",
                safety_approved=True,
            )
            update_job_status(
                job_id,
                "queued",
                increment_retry=True,
                allow_retry_requeue=True,
                worker_id=task_id,
                expected_generation=lease_gen,
                organization_id=org_id,
            )
        except Exception as inner:
            logger.error(f"[Task] Failed to record retry for {job_id}: {inner}")


# ---------------------------------------------------------------------------
# Main GPU job execution task
# ---------------------------------------------------------------------------

@celery_app.task(
    bind=True,
    base=JobTask,
    name="v4.execution.tasks.execute_gpu_job",
    queue="orquanta.jobs",
    max_retries=3,
    # No auto-retry — we handle retries explicitly to avoid duplicate billing
    autoretry_for=(),
    soft_time_limit=7200,
    time_limit=7500,
    acks_late=True,
    reject_on_worker_lost=True,
    track_started=True,
)
def execute_gpu_job(
    self: Task,
    job_id: str,
    intent: str,
    gpu_type: str,
    gpu_count: int,
    script: str = "",
    provider_preference: str | None = None,
    max_cost_usd: float = 50.0,
    max_runtime_minutes: float = 120.0,
    tags: dict | None = None,
) -> dict[str, Any]:
    """
    Execute a GPU job end-to-end.

    This task is idempotent at the job level:
    - If the job is not in 'queued' state, we abort without provisioning.
    - GPU provisioning is a one-shot operation guarded by state machine transition.
    - Retries only occur on transient infrastructure errors BEFORE billable provisioning.
    """
    task_id = self.request.id or str(uuid.uuid4())
    corr_id = (tags or {}).get("correlation_id") or task_id
    logger.info(f"[Task] Starting job={job_id} task={task_id} correlation_id={corr_id}")

    # --- Step 1: Verify job is still queued (guard against duplicate dispatch) ---
    job = get_job_raw(job_id)
    if not job:
        logger.error(f"[Task] Job {job_id} not found in DB — aborting.")
        return {"status": "aborted", "reason": "job_not_found"}

    if job["status"] != "queued":
        logger.warning(
            f"[Task] Job {job_id} is in status '{job['status']}', not 'queued'. "
            f"Skipping execution to prevent duplicate billing."
        )
        return {"status": "skipped", "reason": f"already_{job['status']}"}

    # Provider idempotency: if a provider_job_id already exists, the job has
    # already been provisioned. Do not provision again (prevents duplicate
    # GPU resources and duplicate billing on redelivery after worker loss).
    if job.get("provider_job_id"):
        logger.warning(
            f"[Task] Job {job_id} already has provider_job_id={job.get('provider_job_id')} "
            f"— skipping provisioning to prevent duplicate resources."
        )
        return {"status": "skipped", "reason": "already_provisioned"}

    # --- Step 2: Mark as provisioning (atomic state transition) ---
    transitioned = update_job_status(
        job_id,
        "provisioning",
        celery_task_id=task_id,
        worker_id=task_id,
        expected_generation=job.get("lease_generation") or 0,
        organization_id=job.get("organization_id"),
    )
    if not transitioned:
        logger.warning(f"[Task] Job {job_id} could not transition to provisioning — another worker took it.")
        return {"status": "skipped", "reason": "race_condition"}

    # Establish worker lease — heartbeat begins when worker acquires the job.
    update_job_heartbeat(
        job_id,
        worker_id=task_id,
        lease_minutes=HEARTBEAT_LEASE_MINUTES,
        expected_generation=job.get("lease_generation") or 0,
        organization_id=job.get("organization_id"),
    )

    append_job_event(
        job_id, "provisioning_started",
        message=f"Worker {task_id} began provisioning",
        status="provisioning",
        payload={"task_id": task_id, "correlation_id": corr_id},
        agent="celery_worker",
    )

    t0 = time.time()
    instance_id: str = ""
    provider_name: str = provider_preference or "runpod"
    hourly_rate: float = 0.0
    region: str = "US-TX-3"
    gen = job.get("lease_generation") or 0  # fencing generation, updated after claim_job_lease
    mock_mode = _is_mock_mode(provider_preference)

    try:
        # --- Step 3: Provision GPU (non-retriable once billable resource exists) ---
        if mock_mode:
            instance_id, hourly_rate, region = _mock_provision(job_id, gpu_type, gpu_count, provider_preference)
        else:
            instance_id, provider_name, hourly_rate, region = _real_provision(
                job_id, gpu_type, gpu_count, provider_preference, max_cost_usd, max_runtime_minutes
            )

        booted = update_job_status(
            job_id,
            "booting",
            provider_job_id=instance_id,
            region=region,
            hourly_rate_usd=hourly_rate,
            worker_id=task_id,
            expected_generation=job.get("lease_generation") or 0,
            organization_id=job.get("organization_id"),
        )
        if not booted:
            logger.warning(f"[Task] Job {job_id} booting transition rejected; cleaning up provisioned instance {instance_id}.")
            _safe_terminate(instance_id, provider_name)
            return {"status": "skipped", "reason": "cancelled_during_provision"}
        # Renew lease as job moves from provisioning to booting.
        update_job_heartbeat(
            job_id,
            worker_id=task_id,
            lease_minutes=HEARTBEAT_LEASE_MINUTES,
            expected_generation=job.get("lease_generation") or 0,
            organization_id=job.get("organization_id"),
        )
        append_job_event(
            job_id, "provisioned",
            message=f"Instance {instance_id} launched on {provider_name} @ ${hourly_rate:.3f}/hr",
            status="booting",
            payload={"instance_id": instance_id, "provider": provider_name, "hourly_rate": hourly_rate, "region": region},
            agent="celery_worker",
        )

        # --- Step 4: Wait for boot / execute job ---
        # Establish fencing generation before marking running — a stale worker
        # that lost the lease cannot transition the job to running.
        gen = claim_job_lease(job_id, worker_id=task_id, expected_generation=gen,
                              lease_minutes=HEARTBEAT_LEASE_MINUTES,
                              organization_id=job.get("organization_id"))
        if gen is None:
            logger.warning(f"[Task] Job {job_id} could not claim lease — cleaning up {instance_id} and aborting.")
            _safe_terminate(instance_id, provider_name)
            return {"status": "skipped", "reason": "lease_lost"}
        update_job_status(
            job_id,
            "running",
            worker_id=task_id,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        append_job_event(job_id, "job_running", message="Job started on GPU", status="running", agent="celery_worker")

        # Start heartbeat thread for blocking real execution.
        # Keeps the worker lease alive during long-running GPU jobs so the
        # reconciler does not falsely mark the job as stuck.
        # Passes expected_generation for fencing: if another worker claims
        # the lease (incrementing generation), this heartbeat is rejected
        # and the thread stops.
        _stop_hb = threading.Event()
        _hb_gen = [gen]  # mutable container so the loop sees generation changes

        def _hb_loop():
            while not _stop_hb.is_set():
                _stop_hb.wait(HEARTBEAT_INTERVAL_S)
                if _stop_hb.is_set():
                    break
                try:
                    ok = update_job_heartbeat(
                        job_id,
                        worker_id=task_id,
                        lease_minutes=HEARTBEAT_LEASE_MINUTES,
                        expected_generation=_hb_gen[0],
                        organization_id=job.get("organization_id"),
                    )
                    if not ok:
                        # Heartbeat rejected: ownership lost or generation stale.
                        # Stop renewing — another worker now owns this job.
                        logger.warning(
                            f"[Task] Heartbeat rejected for job={job_id} task={task_id} "
                            f"(generation={_hb_gen[0]}) — stopping lease renewal."
                        )
                        _stop_hb.set()
                        break
                except Exception:
                    pass

        _hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        _hb_thread.start()

        try:
            if mock_mode:
                exit_code, stdout, peak_util, peak_mem = _mock_execute(
                    job_id, intent, gpu_type, gpu_count, task_id=task_id,
                    organization_id=job.get("organization_id"),
                    expected_generation=gen,
                )
            else:
                exit_code, stdout, peak_util, peak_mem = _real_execute(
                    job_id, instance_id, provider_name, script, max_runtime_minutes,
                    gpu_type=gpu_type, gpu_count=gpu_count,
                )
        finally:
            _stop_hb.set()
            _hb_thread.join(timeout=5)

        # --- Step 5: Calculate cost ---
        duration = time.time() - t0
        cost_usd = 0.0 if provider_name == "local" else (duration / 3600.0) * hourly_rate * gpu_count

        # --- Step 6: Mark complete ---
        # Final heartbeat before transitioning to completing.
        update_job_heartbeat(
            job_id,
            worker_id=task_id,
            lease_minutes=HEARTBEAT_LEASE_MINUTES,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        update_job_status(
            job_id,
            "completing",
            worker_id=task_id,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        final_status = "completed" if exit_code == 0 else "failed"
        update_job_status(
            job_id,
            final_status,
            exit_code=exit_code,
            cost_usd=cost_usd,
            duration_seconds=duration,
            gpu_peak_util_pct=peak_util,
            gpu_peak_mem_gb=peak_mem,
            failure_reason=None if exit_code == 0 else f"Job exited with code {exit_code}",
            worker_id=task_id,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        append_job_event(
            job_id,
            "job_completed" if exit_code == 0 else "job_failed",
            message=f"Exit={exit_code} duration={duration:.1f}s cost=${cost_usd:.4f}",
            status=final_status,
            payload={"exit_code": exit_code, "cost_usd": cost_usd, "duration_seconds": duration, "correlation_id": corr_id},
            agent="celery_worker",
        )
        write_audit_entry(
            organization_id=job.get("organization_id"),
            job_id=job_id,
            goal_id=job.get("goal_id"),
            agent_name="celery_worker",
            action=f"execute_gpu_job_{final_status}",
            reasoning=f"Executed on {provider_name}/{instance_id} exit={exit_code}",
            payload={
                "correlation_id": corr_id,
                "provider": provider_name,
                "instance_id": instance_id,
                "gpu_type": gpu_type,
                "gpu_count": gpu_count,
                "exit_code": exit_code,
            },
            outcome="success" if exit_code == 0 else "error",
            cost_impact_usd=cost_usd,
            duration_ms=round(duration * 1000, 1),
            safety_approved=True,
        )
        logger.info(f"[Task] Job {job_id} {final_status} exit={exit_code} cost=${cost_usd:.4f} correlation_id={corr_id}")
        _record_gpu_metering(
            organization_id=job.get("organization_id") or "",
            user_id=job.get("user_id") or "",
            job_id=job_id,
            provider=provider_name,
            gpu_type=gpu_type,
            gpu_count=gpu_count,
            duration_s=duration,
            cost_usd=cost_usd,
            simulated=mock_mode,
        )
        term_res = _safe_terminate(instance_id, provider_name)
        return {
            "status": final_status,
            "exit_code": exit_code,
            "cost_usd": cost_usd,
            "correlation_id": corr_id,
            "termination": term_res,
        }

    except SoftTimeLimitExceeded:
        duration = time.time() - t0
        logger.warning(f"[Task] Job {job_id} hit soft time limit after {duration:.0f}s")
        update_job_status(
            job_id, "failed",
            failure_reason="Exceeded maximum runtime limit",
            worker_id=task_id,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        append_job_event(job_id, "timeout", status="failed", message="Soft time limit exceeded", agent="celery_worker")
        _safe_terminate(instance_id, provider_name)
        return {"status": "failed", "reason": "timeout"}

    except _TransientError as exc:
        # Transient error BEFORE provisioning — safe to retry
        if not instance_id:
            backoff = _jitter_backoff(self.request.retries)
            logger.warning(f"[Task] Transient error (pre-provision) job={job_id}: {exc}. Retrying in {backoff:.1f}s")
            update_job_status(
                job_id, "queued",
                increment_retry=True,
                allow_retry_requeue=True,
                worker_id=task_id,
                expected_generation=gen,
                organization_id=job.get("organization_id"),
            )
            raise self.retry(exc=exc, countdown=backoff, max_retries=3)
        else:
            # Billable resource already exists — do not retry, fail safely
            logger.error(f"[Task] Transient error AFTER provision for job={job_id}: {exc}. NOT retrying (billable resource exists).")
            duration = time.time() - t0
            cost_usd = (duration / 3600.0) * hourly_rate * gpu_count
            update_job_status(
                job_id, "failed",
                failure_reason=f"Infrastructure error after provisioning: {exc}",
                cost_usd=cost_usd,
                duration_seconds=duration,
                worker_id=task_id,
                expected_generation=gen,
                organization_id=job.get("organization_id"),
            )
            _safe_terminate(instance_id, provider_name)
            return {"status": "failed", "reason": str(exc)}

    except Exception as exc:
        duration = time.time() - t0
        cost_usd = (duration / 3600.0) * hourly_rate * gpu_count if hourly_rate else 0.0
        logger.error(f"[Task] Unhandled error job={job_id}: {exc}", exc_info=True)
        update_job_status(
            job_id, "failed",
            failure_reason=str(exc),
            cost_usd=cost_usd if cost_usd else None,
            duration_seconds=duration,
            worker_id=task_id,
            expected_generation=gen,
            organization_id=job.get("organization_id"),
        )
        append_job_event(job_id, "task_error", status="failed", message=str(exc), agent="celery_worker")
        _safe_terminate(instance_id, provider_name)
        return {"status": "failed", "reason": str(exc)}


# ---------------------------------------------------------------------------
# Sentinel task: cancel a running job
# ---------------------------------------------------------------------------

@celery_app.task(
    name="v4.execution.tasks.cancel_job",
    queue="orquanta.jobs",
    max_retries=1,
    soft_time_limit=30,
)
def cancel_job(job_id: str, requested_by: str = "user") -> dict:
    """Mark a job as cancelled and terminate its cloud instance."""
    job = get_job_raw(job_id)
    if not job:
        return {"status": "not_found"}

    if job["status"] in ("completed", "failed", "cancelled"):
        return {"status": "already_terminal", "current_status": job["status"]}

    update_job_status(
        job_id,
        "cancelled",
        failure_reason=f"Cancelled by {requested_by}",
        worker_id=str(uuid.uuid4()),
        expected_generation=job.get("lease_generation") or 0,
        organization_id=job.get("organization_id"),
    )
    append_job_event(
        job_id, "cancelled",
        message=f"Job cancelled by {requested_by}",
        status="cancelled",
        agent="celery_worker",
    )
    write_audit_entry(
        organization_id=job.get("organization_id"),
        job_id=job_id,
        goal_id=job.get("goal_id"),
        agent_name="celery_worker",
        action="cancel_job",
        reasoning=f"Cancelled by {requested_by}",
        payload={"requested_by": requested_by, "provider": job.get("provider")},
        outcome="cancelled",
        safety_approved=True,
    )

    instance_id = job.get("provider_job_id", "")
    provider = job.get("provider", "runpod")
    _safe_terminate(instance_id, provider)

    return {"status": "cancelled"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TransientError(Exception):
    """Signals a transient infrastructure error that is safe to retry."""


def _jitter_backoff(retry_num: int, base: float = 10.0, cap: float = 300.0) -> float:
    """Exponential backoff with full jitter: uniform(0, min(cap, base * 2^n))."""
    ceiling = min(cap, base * (2 ** retry_num))
    return random.uniform(0, ceiling)


def _run_coro_sync(coro_factory):
    """Run an async coroutine factory synchronously, safe inside or outside an active event loop."""
    import asyncio
    import concurrent.futures

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro_factory())).result()


def _record_gpu_metering(
    *,
    organization_id: str,
    user_id: str,
    job_id: str,
    provider: str,
    gpu_type: str,
    gpu_count: int,
    duration_s: float,
    cost_usd: float,
    simulated: bool,
) -> None:
    """Append an idempotent GPU compute usage event to metering_ledger."""
    if not organization_id:
        return
    try:
        from ..database.persistence import record_metering_event

        gpu_hours = round((max(0.0, float(duration_s)) / 3600.0) * max(1, int(gpu_count or 1)), 6)
        record_metering_event(
            organization_id=organization_id,
            user_id=user_id,
            idempotency_key=f"job:{job_id}:compute",
            resource_type="gpu_compute",
            resource_id=job_id,
            provider=provider,
            quantity=gpu_hours,
            unit="gpu_hours",
            provider_cost_usd=float(cost_usd),
            customer_cost_usd=float(cost_usd),
            metadata={"gpu_type": gpu_type, "gpu_count": gpu_count, "simulated": bool(simulated)},
        )
    except Exception as exc:
        logger.debug(f"[Task] GPU metering ledger write skipped for {job_id}: {exc}")


def _safe_terminate(instance_id: str, provider: str) -> dict[str, Any]:
    """Terminate an instance and verify provider-side teardown when in real mode. Never raises."""
    if not instance_id:
        return {"terminated": True, "verified": True, "status": "no_instance", "simulated": True}
    if provider != "local" and _is_mock_mode():
        return {"terminated": True, "verified": False, "status": "mock_terminated", "simulated": True}
    try:
        if provider == "local":
            from ..execution.pipeline import get_pipeline
            from ..providers.local_provider import LocalGPUProvider

            pipe = get_pipeline()
            local_prov = getattr(pipe, "_local_provider", None) or LocalGPUProvider()
            ok = bool(_run_coro_sync(lambda: local_prov.terminate(instance_id)))
            return {"terminated": ok, "verified": ok, "status": "terminated" if ok else "error", "simulated": False}
        from ..providers.provider_router import get_router

        router = get_router()
        p = router._providers.get(provider)
        if not p:
            return {"terminated": False, "verified": False, "status": "provider_unloaded", "simulated": False}

        async def _term_and_verify():
            termed = await p.terminate(instance_id)
            if hasattr(p, "verify_terminated"):
                ver = await p.verify_terminated(instance_id, attempts=2, interval_s=0.3)
                return bool(termed), ver
            return bool(termed), {"verified": False, "status": "unverified"}

        termed, ver = _run_coro_sync(_term_and_verify)
        logger.info(
            f"[Task] Terminated {provider}/{instance_id} (ok={termed}, verified={ver.get('verified')}, status={ver.get('status')})"
        )
        return {
            "terminated": termed,
            "verified": bool(ver.get("verified")),
            "status": str(ver.get("status") or ("terminated" if termed else "error")),
            "simulated": False,
        }
    except Exception as exc:
        logger.error(f"[Task] Failed to terminate {provider}/{instance_id}: {exc}")
        return {"terminated": False, "verified": False, "status": f"error:{exc}", "simulated": False}


def _mock_provision(
    job_id: str, gpu_type: str, gpu_count: int, provider_preference: str | None
) -> tuple[str, float, str]:
    """Return a mock instance tuple (instance_id, hourly_rate, region)."""
    import uuid as _uuid
    rates = {"H100": 2.49, "A100": 1.44, "RTX 4090": 0.74, "T4": 0.26}
    rate = rates.get(gpu_type, 1.44)
    mock_id = f"mock-{_uuid.uuid4().hex[:10]}"
    logger.info(f"[Task] MOCK provision job={job_id} instance={mock_id} @ ${rate}/hr")
    return mock_id, rate, "US-TX-3"


def _mock_execute(
    job_id: str, intent: str, gpu_type: str, gpu_count: int,
    task_id: str | None = None,
    organization_id: str | None = None,
    expected_generation: int | None = None,
) -> tuple[int, str, float, float]:
    """Simulate job execution with realistic delay. Returns (exit_code, stdout, peak_util, peak_mem).

    Renews the worker lease periodically during the simulated execution so that
    long-running mock jobs are not falsely flagged as stuck by the reconciler.
    """
    log_lines = [
        f"[OrQuanta] Starting job {job_id}",
        f"[OrQuanta] GPU: {gpu_count}x {gpu_type} | MOCK mode",
        "[STDOUT] CUDA 12.1 initialized",
        "[STDOUT] Model loaded: 13.4B parameters",
        "[STDOUT] Training: Epoch 1/3 | Loss: 2.84 | GPU Util: 94%",
        "[STDOUT] Training: Epoch 2/3 | Loss: 1.98 | GPU Util: 97%",
        "[STDOUT] Training: Epoch 3/3 | Loss: 1.42 | GPU Util: 96%",
        "[STDOUT] Job completed successfully",
    ]
    for line in log_lines:
        time.sleep(1.5)
        append_job_event(job_id, "log_line", message=line, agent="celery_worker")
        # Renew lease periodically during long-running execution.
        if task_id is not None and organization_id is not None and expected_generation is not None:
            update_job_heartbeat(
                job_id,
                worker_id=task_id,
                lease_minutes=HEARTBEAT_LEASE_MINUTES,
                expected_generation=expected_generation,
                organization_id=organization_id,
            )

    return 0, "\n".join(log_lines), 95.0 + random.uniform(-5, 3), 72.5


def _real_provision(
    job_id: str,
    gpu_type: str,
    gpu_count: int,
    provider_preference: str | None,
    max_cost_usd: float,
    max_runtime_minutes: float,
) -> tuple[str, str, float, str]:
    """Real GPU provisioning via LocalGPUProvider or ProviderRouter."""
    if (provider_preference or "").lower() == "local":
        from ..execution.pipeline import get_pipeline
        from ..providers.local_provider import LocalGPUProvider

        pipe = get_pipeline()
        local_prov = getattr(pipe, "_local_provider", None)
        if local_prov is None:
            local_prov = LocalGPUProvider()
            pipe._local_provider = local_prov
        inst = _run_coro_sync(
            lambda: local_prov.spin_up(gpu_type=gpu_type, gpu_count=gpu_count, tags={"orquanta_job": job_id})
        )
        return inst.instance_id, "local", 0.0, inst.region

    from ..providers.provider_router import get_router
    from ..providers.base_provider import InsufficientCapacityError

    budget_hr = max_cost_usd / max(max_runtime_minutes / 60.0, 0.5)
    router = get_router()
    try:
        instance, _ = _run_coro_sync(
            lambda: router.spin_up_cheapest(
                gpu_type=gpu_type,
                gpu_count=gpu_count,
                spot=True,
                tags={"orquanta_job": job_id},
                budget_usd_hr=budget_hr,
            )
        )
        return instance.instance_id, instance.provider, instance.hourly_cost_usd, instance.region
    except InsufficientCapacityError as exc:
        raise _TransientError(f"No GPU capacity: {exc}") from exc


def _real_execute(
    job_id: str,
    instance_id: str,
    provider: str,
    script: str,
    max_runtime_minutes: float,
    gpu_type: str = "H100",
    gpu_count: int = 1,
) -> tuple[int, str, float, float]:
    """Execute job on a local host or provisioned cloud instance."""
    from ..execution.pipeline import PipelineJob, get_pipeline

    pipeline = get_pipeline()

    def _log_cb(j_id: str, stream: str, line: str):
        append_job_event(j_id, "log_line", message=f"[{stream}] {line}", agent="celery_worker")

    fake_job = PipelineJob(
        job_id=job_id,
        user_id="system",
        intent="celery-task",
        gpu_type=gpu_type,
        gpu_count=gpu_count,
        provider=provider,
        instance_id=instance_id,
        script=script,
    )
    code, stdout, _stderr, peak_util, peak_mem = _run_coro_sync(
        (lambda: pipeline._run_job(fake_job, "", _log_cb, max_runtime_minutes))
        if provider == "local"
        else (lambda: pipeline._run_container_job(fake_job, _log_cb, max_runtime_minutes))
    )
    return int(code), str(stdout or ""), float(peak_util or 0.0), float(peak_mem or 0.0)
