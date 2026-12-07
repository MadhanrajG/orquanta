"""
OrQuanta — Durable Job Submission Bridge
=========================================
This module wraps the existing JobPipeline.submit_job() with:
1. Persistent job creation in PostgreSQL (via job_db.create_job)
2. Outbox event insertion (transactional guarantee for Celery dispatch)
3. Fallback to asyncio background task (when Celery/Redis unavailable)

Existing pipeline in-memory dict is kept for backward compatibility with
routes that call pipeline.get_job() during development/mock mode.
PostgreSQL is the authoritative state once a job is persisted.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from typing import Any

from .job_db import (
    append_job_event,
    create_job,
    get_job,
    get_job_events,
    get_job_raw,
    insert_outbox_event,
    update_job_status,
    list_stuck_jobs,
    write_audit_entry,
)
from ..security.policy_engine import ApprovalRequiredError, Decision, get_enforcer

logger = logging.getLogger("orquanta.execution.durable_pipeline")

REDIS_URL = os.getenv("REDIS_URL", "")
CELERY_ENABLED = bool(REDIS_URL) and os.getenv("CELERY_ENABLED", "true").lower() != "false"


class QueueUnavailableError(RuntimeError):
    """Raised when REQUIRE_DURABLE_QUEUE=true and Redis/Celery dispatch fails."""


def _celery_dispatch_enabled() -> bool:
    """Evaluate Celery dispatch enablement dynamically from runtime env vars."""
    redis_url = os.getenv("REDIS_URL", "")
    celery_flag = os.getenv("CELERY_ENABLED", "true").lower() != "false"
    return bool(redis_url) and celery_flag


def _require_durable_queue() -> bool:
    """Return True when API must fail closed (503) instead of falling back in-memory."""
    explicit = os.getenv("REQUIRE_DURABLE_QUEUE", "").strip().lower()
    if explicit in ("true", "1", "yes"):
        return True
    if explicit in ("false", "0", "no"):
        return False
    env_mode = (os.getenv("ENV") or os.getenv("ORQUANTA_ENV") or "development").lower()
    if env_mode in ("production", "prod", "staging") and not os.getenv("PYTEST_CURRENT_TEST"):
        return True
    return False


def _dispatch_task(
    job_id: str,
    task_kwargs: dict[str, Any],
    *,
    organization_id: str,
    correlation_id: str,
    lease_generation: int = 0,
    worker_id: str | None = None,
) -> str:
    """Dispatch an approved/queued durable job via Celery, outbox, or asyncio fallback."""
    if _celery_dispatch_enabled():
        try:
            from .tasks import execute_gpu_job

            result = execute_gpu_job.apply_async(
                kwargs=task_kwargs,
                queue="orquanta.jobs",
            )
            logger.info(
                f"[DurablePipeline] Job {job_id} dispatched via Celery task {result.id} "
                f"correlation_id={correlation_id}"
            )
            return f"celery:{result.id}"
        except Exception as exc:
            if _require_durable_queue():
                logger.error(
                    f"[DurablePipeline] Durable queue dispatch failed for {job_id} "
                    f"(fail-closed): {exc}"
                )
                update_job_status(
                    job_id,
                    "failed",
                    worker_id=worker_id or "api",
                    expected_generation=lease_generation,
                    organization_id=organization_id,
                    failure_reason=f"Durable queue unavailable: {exc}",
                )
                append_job_event(
                    job_id,
                    "queue_unavailable",
                    message=f"Queue dispatch failed (fail-closed): {exc}",
                    status="failed",
                    payload={"correlation_id": correlation_id},
                    agent="api",
                )
                write_audit_entry(
                    organization_id=organization_id,
                    job_id=job_id,
                    agent_name="api",
                    action="job.queue_unavailable",
                    reasoning=f"Durable queue unavailable (fail-closed): {exc}",
                    payload={"error": str(exc), "correlation_id": correlation_id},
                    outcome="error",
                    safety_approved=True,
                )
                raise QueueUnavailableError(f"Durable queue unavailable: {exc}") from exc

            logger.warning(
                f"[DurablePipeline] Celery dispatch failed for {job_id}: {exc}. Writing to outbox."
            )
            insert_outbox_event(
                aggregate_type="job",
                aggregate_id=job_id,
                event_type="submit_job",
                payload=task_kwargs,
            )
            append_job_event(
                job_id,
                "outbox_queued",
                message="Broker unavailable; queued to transactional outbox for retry",
                status="queued",
                payload={"correlation_id": correlation_id, "error": str(exc)},
                agent="api",
            )
            write_audit_entry(
                organization_id=organization_id,
                job_id=job_id,
                agent_name="api",
                action="job.outbox_queued",
                reasoning="Broker unavailable; queued to transactional outbox",
                payload={"reason": str(exc), "correlation_id": correlation_id},
                outcome="queued_outbox",
                safety_approved=True,
            )
            return "outbox"

    if _require_durable_queue():
        raise QueueUnavailableError(
            "Durable queue required (REQUIRE_DURABLE_QUEUE=true) but REDIS_URL/Celery is not configured."
        )

    _dispatch_asyncio_fallback(task_kwargs)
    return "asyncio"


def submit_durable_job(
    *,
    intent: str,
    gpu_type: str,
    gpu_count: int,
    user_id: str,
    organization_id: str,
    script: str = "",
    provider_preference: str | None = None,
    max_cost_usd: float = 50.0,
    max_runtime_minutes: float = 120.0,
    tags: dict | None = None,
    goal_id: str | None = None,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """
    Create a durable job record and dispatch for execution.

    Guarantees:
    - PolicyEnforcer and SafetyGovernor gates run before creating a queued job.
    - Job is persisted to PostgreSQL/SQLite before dispatch.
    - Idempotency: same idempotency_key returns existing job, never creates duplicate.
    - Dispatch: via Celery (if Redis available), fail-closed 503 if required, outbox/asyncio otherwise.
    - Immutable audit entries recorded for submission, gating, and outbox fallback.
    """
    from ..agents.safety_governor import EmergencyStop, get_governor

    gov = get_governor()
    if gov.is_stopped:
        raise EmergencyStop(
            f"System halted by SafetyGovernor emergency stop: {gov._stop_reason or 'active'}."
        )

    corr_id = correlation_id or str((tags or {}).get("correlation_id") or "") or str(uuid.uuid4())
    idem_key = idempotency_key or str(uuid.uuid4())
    merged_tags = {**(tags or {}), "correlation_id": corr_id}

    # --- Policy & cost approval gate at the execution boundary -------------
    enforcer = get_enforcer()
    tenant_id = organization_id or user_id
    policy_result = None
    needs_approval = False
    approval_reason = ""
    try:
        policy_result = enforcer.enforce(
            actor_id=user_id,
            actor_type="human",
            tenant_id=tenant_id,
            resource_type="gpu",
            resource_id=idem_key,
            action="provision",
            context={
                "estimated_cost_usd": max_cost_usd,
                "tenant_budget_usd": float(os.getenv("SAFETY_MAX_DAILY_SPEND_USD", "5000.0")),
                "gpu_type": gpu_type,
                "gpu_count": gpu_count,
                "provider_preference": provider_preference,
            },
            raise_on_deny=True,
        )
        if policy_result and policy_result.decision == Decision.REQUIRE_APPROVAL:
            needs_approval = True
            approval_reason = policy_result.reason
    except ApprovalRequiredError as exc:
        needs_approval = True
        policy_result = getattr(exc, "result", None)
        approval_reason = str(exc)

    req_hi = os.getenv("REQUIRE_HIGH_COST_APPROVAL", "true").lower() != "false"
    if (
        not needs_approval
        and req_hi
        and (provider_preference or "").lower() != "local"
        and float(max_cost_usd) > float(gov.auto_approve_limit)
    ):
        needs_approval = True
        approval_reason = (
            f"Job budget ${float(max_cost_usd):.2f} exceeds SafetyGovernor auto-approve limit "
            f"(${gov.auto_approve_limit:.2f})."
        )

    if not needs_approval and _require_durable_queue() and not _celery_dispatch_enabled():
        raise QueueUnavailableError(
            "Durable queue required (REQUIRE_DURABLE_QUEUE=true) but REDIS_URL/Celery is not configured."
        )

    initial_status = "pending_approval" if needs_approval else "queued"
    job_metadata = {
        "tags": merged_tags,
        "correlation_id": corr_id,
        "script": script,
        "provider_preference": provider_preference,
        "max_cost_usd": max_cost_usd,
        "max_runtime_minutes": max_runtime_minutes,
        "approval_required": needs_approval,
        "approval_reason": approval_reason or None,
        "policy_decision": (
            {
                "decision": policy_result.decision.value,
                "policy_id": policy_result.policy_id,
                "reason": policy_result.reason,
            }
            if policy_result
            else None
        ),
    }

    # 1. Persist to DB (idempotent)
    job = create_job(
        intent=intent,
        gpu_type=gpu_type,
        gpu_count=gpu_count,
        user_id=user_id,
        organization_id=organization_id,
        script=script,
        provider=provider_preference,
        max_cost_usd=max_cost_usd,
        max_runtime_minutes=int(max_runtime_minutes),
        idempotency_key=idem_key,
        metadata=job_metadata,
        goal_id=goal_id,
        initial_status=initial_status,
    )
    job_id = job["id"]

    # If job already existed (idempotent replay), return it without re-dispatching
    existing_events = get_job_events(job_id, organization_id=organization_id, limit=1)
    if existing_events or job.get("status") != initial_status:
        logger.info(
            f"[DurablePipeline] Idempotent replay for job {job_id} "
            f"(status={job.get('status')}) — returning existing."
        )
        job.setdefault("dispatch_via", "idempotent_replay")
        return job

    if needs_approval:
        append_job_event(
            job_id,
            "job_pending_approval",
            message=f"Job held for admin approval: {approval_reason}",
            status="pending_approval",
            payload={
                "gpu_type": gpu_type,
                "gpu_count": gpu_count,
                "provider": provider_preference,
                "max_cost_usd": max_cost_usd,
                "correlation_id": corr_id,
            },
            agent="policy",
        )
        write_audit_entry(
            organization_id=organization_id,
            job_id=job_id,
            goal_id=goal_id,
            agent_name="policy_enforcer",
            action="job.pending_approval",
            reasoning=approval_reason,
            payload={
                "actor": user_id,
                "max_cost_usd": max_cost_usd,
                "correlation_id": corr_id,
            },
            outcome="pending_approval",
            safety_approved=False,
        )
        job["dispatch_via"] = "pending_approval"
        logger.warning(
            f"[DurablePipeline] Job {job_id} BLOCKED pending admin approval: {approval_reason}"
        )
        return job

    # 2. Append creation event + audit entry
    append_job_event(
        job_id,
        "job_created",
        message=f"Job created: {intent[:80]}",
        status="queued",
        payload={
            "gpu_type": gpu_type,
            "gpu_count": gpu_count,
            "provider": provider_preference,
            "correlation_id": corr_id,
        },
        agent="api",
    )
    write_audit_entry(
        organization_id=organization_id,
        job_id=job_id,
        goal_id=goal_id,
        agent_name="api",
        action="job.submit",
        reasoning=f"Durable job submitted by {user_id}",
        payload={
            "actor": user_id,
            "gpu_type": gpu_type,
            "gpu_count": gpu_count,
            "provider": provider_preference,
            "max_cost_usd": max_cost_usd,
            "correlation_id": corr_id,
        },
        outcome="success",
        safety_approved=True,
    )

    # 3. Dispatch via Celery + outbox, fail-closed 503, or asyncio fallback
    task_kwargs = {
        "job_id": job_id,
        "intent": intent,
        "gpu_type": gpu_type,
        "gpu_count": gpu_count,
        "script": script,
        "provider_preference": provider_preference,
        "max_cost_usd": max_cost_usd,
        "max_runtime_minutes": max_runtime_minutes,
        "tags": merged_tags,
    }

    dispatched_via = _dispatch_task(
        job_id,
        task_kwargs,
        organization_id=organization_id,
        correlation_id=corr_id,
    )

    logger.info(
        f"[DurablePipeline] Job {job_id} queued, dispatch={dispatched_via} correlation_id={corr_id}"
    )
    job["dispatch_via"] = dispatched_via
    return job


def approve_durable_job(
    job_id: str,
    approver_id: str,
    organization_id: str | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Approve a pending_approval durable job, transition it to queued, and dispatch."""
    job = get_job(job_id, organization_id=organization_id) if organization_id is not None else get_job_raw(job_id)
    if not job:
        return {"error": "job_not_found"}
    if job.get("status") != "pending_approval":
        return {"error": "not_pending_approval", "status": job.get("status")}

    job_org = str(job.get("organization_id") or "")
    raw_meta = job.get("metadata")
    meta = json.loads(raw_meta) if isinstance(raw_meta, str) else dict(raw_meta or {})
    tags = dict(meta.get("tags") or {})
    corr_id = correlation_id or meta.get("correlation_id") or tags.get("correlation_id") or str(uuid.uuid4())
    tags["correlation_id"] = corr_id

    ok = update_job_status(
        job_id,
        "queued",
        worker_id=job.get("worker_id") or "api",
        expected_generation=int(job.get("lease_generation") or 0),
        organization_id=job_org,
    )
    if not ok:
        return {"error": "transition_failed", "status": job.get("status")}

    append_job_event(
        job_id,
        "job_approved",
        message=f"Approved by {approver_id}",
        status="queued",
        payload={"approver_id": approver_id, "correlation_id": corr_id},
        agent="admin",
    )
    write_audit_entry(
        organization_id=job_org,
        job_id=job_id,
        goal_id=job.get("goal_id"),
        agent_name="admin",
        action="job.approve",
        reasoning=f"Approved by {approver_id}",
        payload={
            "approver_id": approver_id,
            "previous_status": "pending_approval",
            "correlation_id": corr_id,
        },
        outcome="success",
        safety_approved=True,
    )

    task_kwargs = {
        "job_id": job_id,
        "intent": job.get("intent", ""),
        "gpu_type": job.get("gpu_type", "H100"),
        "gpu_count": int(job.get("gpu_count") or 1),
        "script": meta.get("script") or job.get("script") or "",
        "provider_preference": meta.get("provider_preference") or job.get("provider"),
        "max_cost_usd": float(meta.get("max_cost_usd") or job.get("max_cost_usd") or 50.0),
        "max_runtime_minutes": float(meta.get("max_runtime_minutes") or job.get("max_runtime_minutes") or 120.0),
        "tags": tags,
    }
    dispatched_via = _dispatch_task(
        job_id,
        task_kwargs,
        organization_id=job_org,
        correlation_id=corr_id,
        lease_generation=int(job.get("lease_generation") or 0),
        worker_id=job.get("worker_id") or "api",
    )
    return {
        "job_id": job_id,
        "status": "queued",
        "approved_by": approver_id,
        "dispatch_via": dispatched_via,
    }


def cancel_durable_job(
    job_id: str,
    user_id: str | None = None,
    organization_id: str | None = None,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Cancel a durable job with tenant enforcement and audit logging."""
    job = get_job(job_id, organization_id=organization_id) if organization_id is not None else get_job_raw(job_id)
    if not job:
        if organization_id is not None and get_job_raw(job_id) is not None:
            return {"error": "unauthorized"}
        return {"error": "job_not_found"}

    status_now = job.get("status")
    if status_now in ("completed", "failed", "cancelled"):
        return {"error": "already_finished", "status": status_now}

    job_org = str(job.get("organization_id") or "")
    raw_meta = job.get("metadata")
    meta = json.loads(raw_meta) if isinstance(raw_meta, str) else dict(raw_meta or {})
    corr_id = correlation_id or meta.get("correlation_id") or str(uuid.uuid4())

    ok = update_job_status(
        job_id,
        "cancelled",
        worker_id=job.get("worker_id") or "api",
        expected_generation=int(job.get("lease_generation") or 0),
        organization_id=job_org,
        failure_reason=f"Cancelled by {user_id or 'user'}",
    )
    if not ok:
        return {"error": "transition_failed", "status": job.get("status")}

    instance_id = job.get("provider_job_id")
    provider = job.get("provider")
    term_res: dict[str, Any] = {"terminated": True, "verified": True, "status": "no_instance", "simulated": True}
    if instance_id and provider:
        try:
            from .tasks import _safe_terminate

            res = _safe_terminate(instance_id, provider)
            if isinstance(res, dict):
                term_res = res
        except Exception as exc:
            logger.warning(f"[DurablePipeline] Terminate failed for {job_id}: {exc}")
            term_res = {"terminated": False, "verified": False, "status": f"error:{exc}", "simulated": False}

    append_job_event(
        job_id,
        "job_cancelled",
        message="Job cancelled via API",
        status="cancelled",
        payload={"actor": user_id or "user", "correlation_id": corr_id, "termination": term_res},
        agent="api",
    )
    write_audit_entry(
        organization_id=job_org,
        job_id=job_id,
        goal_id=job.get("goal_id"),
        agent_name="api",
        action="job.cancel",
        reasoning=f"Job cancelled by {user_id or 'user'}",
        payload={
            "actor": user_id or "user",
            "previous_status": status_now,
            "provider_job_id": instance_id,
            "termination": term_res,
            "correlation_id": corr_id,
        },
        outcome="cancelled",
        safety_approved=True,
    )
    return {
        "job_id": job_id,
        "status": "cancelled",
        "termination_verified": bool(term_res.get("verified")),
        "termination": term_res,
    }


_FALLBACK_WORKERS: set = set()
_FALLBACK_LOCK = __import__("threading").Lock()


def _dispatch_asyncio_fallback(task_kwargs: dict) -> None:
    """
    Fallback: run the canonical ``execute_gpu_job`` task in a detached daemon
    thread when Celery/Redis is unavailable.

    The job MUST NOT run on the request-scoped asyncio loop. When the HTTP
    response returns, that loop is torn down and any ``asyncio.create_task``
    job is cancelled; ``Pipeline._execute`` maps ``CancelledError`` to
    CANCELLED, leaving the job permanently CANCELLED with only a
    ``job_created`` event and no completion/usage record. Running the same
    Celery task function in its own thread survives the request lifecycle and
    persists the full event chain (provisioning_started → job_running →
    job_completed) plus billing, exactly like the worker path.
    """
    import threading

    def _runner() -> None:
        try:
            from .tasks import execute_gpu_job

            execute_gpu_job(**task_kwargs)
        except Exception as exc:  # noqa: BLE001 - log and swallow; job already persisted
            logger.error(f"[DurablePipeline] Asyncio fallback failed: {exc}", exc_info=True)

    worker = threading.Thread(
        target=_runner,
        name=f"job-fallback-{task_kwargs.get('job_id')}",
        daemon=True,
    )
    with _FALLBACK_LOCK:
        _FALLBACK_WORKERS.add(worker)
    worker.start()


def get_durable_job(
    job_id: str,
    organization_id: str | None = None,
    *,
    allow_unscoped: bool = False,
) -> dict | None:
    """
    Retrieve job state from PostgreSQL/SQLite.
    Falls back to in-memory pipeline state if DB unavailable.

    Tenant isolation: if organization_id is provided, the job must belong
    to that organization; otherwise None is returned unless allow_unscoped=True (admin).
    """
    try:
        job = (
            get_job(job_id, organization_id=organization_id)
            if organization_id is not None
            else (get_job_raw(job_id) if allow_unscoped else None)
        )
        if job:
            # Enrich with event history count
            events = get_job_events(
                job_id,
                organization_id=organization_id or str(job.get("organization_id") or ""),
                limit=5,
            )
            job["recent_events"] = events
            return job
    except Exception as exc:
        logger.warning(f"[DurablePipeline] DB lookup failed for {job_id}: {exc}")

    # Fallback to in-memory pipeline
    try:
        from .pipeline import get_pipeline
        pipeline_job = get_pipeline().get_job(job_id, organization_id=organization_id)
        if pipeline_job:
            return pipeline_job.to_dict()
    except Exception:
        pass

    return None


def get_durable_job_history(
    job_id: str,
    organization_id: str | None = None,
    *,
    allow_unscoped: bool = False,
) -> list[dict]:
    """Return the full event history for a job from the DB."""
    try:
        effective_org = organization_id
        if effective_org is None and allow_unscoped:
            raw = get_job_raw(job_id)
            effective_org = str(raw.get("organization_id") or "") if raw else None
        return get_job_events(job_id, organization_id=effective_org, limit=500)
    except Exception as exc:
        logger.warning(f"[DurablePipeline] get_job_history failed: {exc}")
        return []
