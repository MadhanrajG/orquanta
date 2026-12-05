"""OrQuanta Agentic v1.0  -  Jobs Router (CRUD /api/v1/jobs).

This router is the production job API. It routes all job submission
through the real JobPipeline which handles:
  - Provider selection (RunPod first, cheapest)
  - Pod provisioning + SSH execution
  - Live log streaming via WebSocket
  - Billing deduction on completion
  - Job state persistence
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from ..middleware.auth import get_current_user, require_admin
from ..middleware.rate_limit import rate_limit_dependency
from ..models.schemas import JobCreateRequest
from ...execution.pipeline import get_pipeline, JobStatus

logger = logging.getLogger("orquanta.routers.jobs")
router = APIRouter(prefix="/api/v1/jobs", tags=["Jobs"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create and schedule a GPU job",
)
async def create_job(
    request: JobCreateRequest,
    user: dict = Depends(get_current_user),
    _: None = Depends(rate_limit_dependency),
) -> dict[str, Any]:
    """
    Schedule a GPU job  -  routes through the production JobPipeline.

    The pipeline will:
    1. Select the cheapest available provider (RunPod first @ $2.49/hr for H100)
    2. Spin up a GPU pod
    3. Execute the job via SSH with real-time log streaming
    4. Deduct cost from your billing account
    5. Terminate the instance on completion

    Poll GET /api/v1/jobs/{job_id} for status, or subscribe to
    WebSocket at /ws/agent-stream for live log streaming.
    """
    pipeline = get_pipeline()

    # Generate job script from intent if not provided (local uses Python adapter default directly)
    explicit_script = getattr(request, "script", None)
    if explicit_script:
        script = explicit_script
    elif request.provider == "local":
        script = ""
    else:
        script = _intent_to_script(
            intent=request.intent,
            gpu_type=request.gpu_type or "H100",
            gpu_count=request.gpu_count or 1,
        )

    try:
        job = await pipeline.submit_job(
            user_id=user["sub"],
            organization_id=user.get("org_id"),
            intent=request.intent,
            script=script,
            gpu_type=request.gpu_type or "H100",
            gpu_count=request.gpu_count or 1,
            provider_preference=request.provider,
            max_cost_usd=request.max_cost_usd or 50.0,
            max_runtime_minutes=request.max_runtime_minutes or 120.0,
            tags={"goal_id": request.goal_id} if request.goal_id else {},
        )
    except Exception as exc:
        if exc.__class__.__name__ == "EmergencyStop":
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
        raise

    logger.info(f"[Jobs] {job.job_id} submitted for user {user.get('email', '?')}")
    return {
        **job.to_dict(),
        "message": "Job submitted. Poll this endpoint or watch WebSocket /ws/agent-stream for live updates.",
        "ws_channel": "/ws/agent-stream",
    }


@router.get("")
@router.get(
    "/",
    summary="List GPU jobs",
)
async def list_jobs(
    status_filter: str | None = Query(None, alias="status", description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """List GPU jobs for the current user with optional status filtering."""
    pipeline = get_pipeline()
    org_id = user.get("org_id") if user.get("role") != "admin" else None
    jobs = pipeline.list_jobs(organization_id=org_id, status=status_filter)
    paginated = jobs[offset: offset + limit]
    stats = pipeline.get_stats()
    by_status = stats.get("by_status", {})
    queued_count = by_status.get(JobStatus.QUEUED, 0)
    active_count = sum(
        by_status.get(s, 0)
        for s in (JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING)
    )
    return {
        "jobs": paginated,
        "total": len(jobs),
        "offset": offset,
        "limit": limit,
        "stats": stats,
        "queue_status": {
            "total_jobs": stats.get("total", len(jobs)),
            "queued_jobs": queued_count,
            "active_bins": active_count,
        },
    }


@router.get(
    "/queue/status",
    summary="Get scheduler queue and pipeline status",
)
async def queue_status(
    _: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Get current pipeline stats: total jobs, cost, GPU-hours used."""
    pipeline = get_pipeline()
    stats = pipeline.get_stats()
    return {
        "pipeline_stats": stats,
        "active_jobs": sum(1 for _ in [JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING]
                           if stats["by_status"].get(_, 0) > 0),
    }


@router.get(
    "/{job_id}",
    summary="Get job details and live status",
)
async def get_job(
    job_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Get detailed status, logs, GPU metrics, and cost for a specific job."""
    pipeline = get_pipeline()
    org_id = user.get("org_id") if user.get("role") != "admin" else None
    job = pipeline.get_job(job_id, organization_id=org_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return job.to_dict()


@router.delete(
    "/{job_id}",
    summary="Cancel a GPU job",
)
async def cancel_job(
    job_id: str,
    request_obj: Request,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Cancel a queued, pending_approval, or running job.
    Running jobs will have their GPU instance terminated.
    """
    pipeline = get_pipeline()
    org_id = user.get("org_id") if user.get("role") != "admin" else None
    result = await pipeline.cancel_job(
        job_id=job_id,
        organization_id=org_id,
    )
    if result.get("error") == "job_not_found":
        from ...execution.durable_pipeline import cancel_durable_job

        durable_org = (user.get("org_id") or user.get("sub")) if user.get("role") != "admin" else None
        result = cancel_durable_job(
            job_id=job_id,
            user_id=user.get("sub"),
            organization_id=durable_org,
            correlation_id=request_obj.headers.get("x-request-id"),
        )
    if result.get("error") == "job_not_found":
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    if result.get("error") == "unauthorized":
        raise HTTPException(status_code=403, detail="Access denied")
    if result.get("error") == "already_finished":
        raise HTTPException(
            status_code=409,
            detail=f"Job '{job_id}' is already finished ({result.get('status')}).",
        )
    return result


@router.post(
    "/{job_id}/approve",
    summary="Approve a pending-approval GPU job (admin only)",
)
async def approve_job(
    job_id: str,
    request_obj: Request,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Approve a job gated by cost/policy thresholds so execution can begin."""
    pipeline = get_pipeline()
    approver_id = admin.get("email", admin.get("sub", "admin"))
    res = await pipeline.approve_job(job_id=job_id, approver_id=approver_id)
    if res.get("error") == "job_not_found":
        from ...execution.durable_pipeline import QueueUnavailableError, approve_durable_job

        try:
            res = approve_durable_job(
                job_id=job_id,
                approver_id=approver_id,
                organization_id=None,
                correlation_id=request_obj.headers.get("x-request-id"),
            )
        except QueueUnavailableError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if res.get("error") == "job_not_found":
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    if res.get("error") == "not_pending_approval":
        raise HTTPException(status_code=409, detail=f"Job '{job_id}' is in status '{res.get('status')}', not pending_approval.")
    return res


@router.post(
    "/{job_id}/retry",
    status_code=status.HTTP_201_CREATED,
    summary="Retry a failed or cancelled GPU job",
)
async def retry_job(
    job_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Create and queue a fresh retry execution for a failed/cancelled job."""
    pipeline = get_pipeline()
    org_id = user.get("org_id") if user.get("role") != "admin" else None
    res = await pipeline.retry_job(job_id=job_id, user_id=user["sub"], organization_id=org_id)
    if isinstance(res, dict):
        if res.get("error") == "job_not_found":
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        if res.get("error") == "unauthorized":
            raise HTTPException(status_code=403, detail="Access denied")
        raise HTTPException(status_code=409, detail=f"Job '{job_id}' cannot be retried in status '{res.get('status')}'.")
    return {
        **res.to_dict(),
        "retried_from": job_id,
        "message": f"Retry job {res.job_id} queued.",
    }




# ---------------------------------------------------------------------------
# Phase 2 endpoints — durable job submission and observability
# ---------------------------------------------------------------------------

@router.post(
    "/durable",
    status_code=status.HTTP_201_CREATED,
    summary="Create a durable GPU job (DB-persisted, Celery-dispatched)",
)
async def create_durable_job(
    request: JobCreateRequest,
    request_obj: Request,
    user: dict = Depends(get_current_user),
    _: None = Depends(rate_limit_dependency),
) -> dict[str, Any]:
    """
    Submit a GPU job via the durable execution engine.
    - Job state is immediately persisted to PostgreSQL.
    - Dispatched to Celery worker (Redis required) or asyncio fallback.
    - Idempotency key supported: pass X-Idempotency-Key header.
    - Job survives API restart — recoverable from DB.
    """
    from ...execution.durable_pipeline import QueueUnavailableError, submit_durable_job

    org_id = user.get("org_id") or user.get("sub")  # fallback for dev
    idem_key = request_obj.headers.get("x-idempotency-key")
    corr_id = request_obj.headers.get("x-request-id")

    script = getattr(request, "script", None) or _intent_to_script(
        intent=request.intent,
        gpu_type=request.gpu_type or "H100",
        gpu_count=request.gpu_count or 1,
    )

    try:
        job = submit_durable_job(
            intent=request.intent,
            gpu_type=request.gpu_type or "H100",
            gpu_count=request.gpu_count or 1,
            user_id=user["sub"],
            organization_id=org_id,
            script=script,
            provider_preference=request.provider,
            max_cost_usd=request.max_cost_usd or 50.0,
            max_runtime_minutes=request.max_runtime_minutes or 120.0,
            tags={"goal_id": request.goal_id} if request.goal_id else {},
            goal_id=request.goal_id,
            idempotency_key=idem_key,
            correlation_id=corr_id,
        )
    except Exception as exc:
        if exc.__class__.__name__ == "PolicyDeniedError":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
        if exc.__class__.__name__ == "EmergencyStop" or isinstance(exc, QueueUnavailableError):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
        raise

    logger.info(f"[Jobs] Durable job {job['id']} submitted for user {user.get('email', '?')}")
    return {
        **job,
        "message": (
            "Job pending admin approval. Approve via POST /api/v1/jobs/{id}/approve."
            if job.get("status") == "pending_approval"
            else "Job submitted durably. Poll GET /api/v1/jobs/{id}/status or watch /ws/agent-stream."
        ),
        "ws_channel": "/ws/agent-stream",
    }


@router.get(
    "/{job_id}/events",
    summary="Get job event history",
)
async def get_job_events(
    job_id: str,
    limit: int = Query(200, ge=1, le=500),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Return the immutable event history for a job.
    Includes: provisioning, execution, log lines, retries, reconciliation events.
    Tenant-isolated: non-admins can only view their own jobs.
    """
    from ...execution.durable_pipeline import get_durable_job, get_durable_job_history

    is_admin = user.get("role") == "admin"
    caller_org = None if is_admin else (user.get("org_id") or user.get("sub"))
    job = get_durable_job(job_id, organization_id=caller_org, allow_unscoped=is_admin)
    if not job:
        raw_exists = get_durable_job(job_id, organization_id=None, allow_unscoped=True)
        if raw_exists and not is_admin:
            raise HTTPException(status_code=403, detail="Access denied")
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")

    events = get_durable_job_history(
        job_id,
        organization_id=caller_org,
        allow_unscoped=is_admin,
    )
    return {
        "job_id": job_id,
        "status": job.get("status"),
        "event_count": len(events),
        "events": events[:limit],
    }


@router.get(
    "/{job_id}/status",
    summary="Get durable job status from DB",
)
async def get_durable_job_status(
    job_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Get live job status directly from PostgreSQL.
    More reliable than the in-memory pipeline for jobs that survived a restart.
    """
    from ...execution.durable_pipeline import get_durable_job

    is_admin = user.get("role") == "admin"
    caller_org = None if is_admin else (user.get("org_id") or user.get("sub"))
    job = get_durable_job(job_id, organization_id=caller_org, allow_unscoped=is_admin)
    if not job:
        raw_exists = get_durable_job(job_id, organization_id=None, allow_unscoped=True)
        if raw_exists and not is_admin:
            raise HTTPException(status_code=403, detail="Access denied")
        # Fallback to in-memory pipeline
        pipeline = get_pipeline()
        org_id = user.get("org_id") if not is_admin else None
        in_mem = pipeline.get_job(job_id, organization_id=org_id)
        if not in_mem:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return in_mem.to_dict()

    return job


def _shell_quote(s: str) -> str:
    """Single-quote a string for safe bash interpolation (prevents injection)."""
    return "'" + s.replace("'", "'\"'\"'") + "'"


def _intent_to_script(intent: str, gpu_type: str, gpu_count: int) -> str:
    """Convert a plain-English intent into a minimal GPU job script.

    Intent is assigned via single-quoted variable assignment so that no
    shell metacharacters ($(...), backticks, etc.) can execute.
    """
    q_intent = _shell_quote(intent)
    q_gpu = _shell_quote(gpu_type)
    return f"""#!/bin/bash
set -euo pipefail
INTENT={q_intent}
GPU_TYPE={q_gpu}
GPU_COUNT={gpu_count}
echo "=== OrQuanta GPU Job ==="
printf 'Intent: %s\\n' "$INTENT"
printf 'GPU: %sx %s\\n' "$GPU_COUNT" "$GPU_TYPE"
echo "Started: $(date -u)"
echo ""
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>/dev/null || echo "GPU info unavailable"
echo ""
echo "=== Running workload ==="
echo "Job ready  -  attach your script or use the script field in the API."
echo "=== Completed: $(date -u) ==="
"""
