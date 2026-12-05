"""OrQuanta Agentic v1.0  -  Agents Router."""
from __future__ import annotations
import logging
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from ..middleware.auth import get_current_user, require_admin
from ...agents.master_orchestrator import get_orchestrator
from ...agents.safety_governor import get_governor

logger = logging.getLogger("orquanta.routers.agents")
router = APIRouter(prefix="/api/v1/agents", tags=["Agents"])


class ErgoExecuteRequest(BaseModel):
    agent_id: str = Field(..., pattern="^(software_engineering|devops_infrastructure|gpu_operations|workflow_automation)$")
    goal: str = Field(..., min_length=4, max_length=4000)
    model_id: str = Field(default="amazon-ergo-1.0", max_length=120)
    max_steps: Optional[int] = Field(default=None, ge=1, le=16)
    max_cost_usd: Optional[float] = Field(default=None, ge=0.05, le=50.0)
    allow_offline_fallback: bool = True


class ErgoRejectRequest(BaseModel):
    reason: str = Field(default="Rejected by human reviewer.", min_length=2, max_length=500)


def _record_ergo_usage(user: dict, rec_dict: dict[str, Any]) -> None:
    if not rec_dict.get("llm_used"):
        return
    usage = rec_dict.get("usage") or {}
    total_tok = int(usage.get("total_tokens") or 0)
    if total_tok <= 0:
        return
    try:
        from ...database.workspace_persistence import create_usage_record
        provider = "ergo_self_hosted" if str(rec_dict.get("model_id", "")).startswith("ergo/") else "bedrock"
        create_usage_record(
            user_id=user.get("sub", ""),
            organization_id=user.get("org_id", ""),
            provider=provider,
            model=rec_dict.get("model_id", "amazon-ergo-1.0"),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=total_tok,
            cost_usd=float(usage.get("cost_usd") or 0.0),
            duration_ms=None,
            status="success",
        )
    except Exception as exc:
        logger.debug("[Agents] usage record skipped: %s", type(exc).__name__)

AGENT_DESCRIPTIONS = {
    "scheduler_agent": "GPU job queue management, priority scoring, bin-packing, preemption",
    "cost_optimizer_agent": "Real-time spot price monitoring, budget enforcement, provider switching",
    "healing_agent": "Continuous health monitoring, OOM detection, anomaly detection, auto-restart",
    "forecast_agent": "GPU demand forecasting, capacity planning, pre-provisioning recommendations",
    "master_orchestrator": "Central ReAct brain, goal decomposition, task dispatch, result synthesis",
}


@router.get("")
@router.get("/", summary="List all agent statuses")
async def list_agents(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return status of all OrQuanta agents and the emergency stop state."""
    orchestrator = get_orchestrator()
    governor = get_governor()
    statuses = orchestrator.get_agent_statuses()
    agents = [
        {"name": name, "status": status, "description": AGENT_DESCRIPTIONS.get(name, ""),
         "active_tasks": 0 if status in ("idle", "paused") else 1}
        for name, status in statuses.items()
    ]
    return {"agents": agents, "emergency_stop_active": governor.is_stopped,
            "governor_stats": governor.get_stats()}


@router.get("/capabilities", summary="Inspect agent offline & LLM capability registry")
async def list_agent_capabilities(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return accurate per-agent capability matrix grounded in actual runtime availability."""
    from ...agents.capability_registry import build_agent_capability_report
    return build_agent_capability_report()


# ---------------------------------------------------------------------------
# Amazon Ergo 1.0 Governed Agent Runtime Endpoints
# ---------------------------------------------------------------------------

@router.get("/ergo/profiles", summary="List Amazon Ergo 1.0 specialist agent profiles and tool schemas")
async def list_ergo_profiles(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    rt = get_orchestrator().ergo_runtime
    profiles = rt.list_profiles()
    return {"profiles": profiles, "total": len(profiles), "default_model_id": "amazon-ergo-1.0"}


@router.post("/ergo/execute", summary="Execute a governed Amazon Ergo 1.0 agent run")
async def execute_ergo_agent(
    body: ErgoExecuteRequest,
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    org_id = current_user.get("org_id")
    user_id = current_user.get("sub")
    if not org_id or not user_id:
        raise HTTPException(status_code=403, detail="Organisation context required.")

    rt = get_orchestrator().ergo_runtime
    try:
        rec = await rt.start_execution(
            agent_id=body.agent_id,
            goal=body.goal,
            user_id=user_id,
            organization_id=org_id,
            user_role=current_user.get("role", "developer"),
            model_id=body.model_id,
            max_steps=body.max_steps,
            max_cost_usd=body.max_cost_usd,
            allow_offline_fallback=body.allow_offline_fallback,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    res = rec.to_dict()
    _record_ergo_usage(current_user, res)
    return res


@router.get("/ergo/executions", summary="List tenant-scoped Amazon Ergo agent executions")
async def list_ergo_executions(
    agent_id: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    org_id = current_user.get("org_id") or ""
    user_id = current_user.get("sub") or ""
    rt = get_orchestrator().ergo_runtime
    rows = rt.list_executions(
        user_id=user_id,
        organization_id=org_id,
        role=current_user.get("role", "developer"),
        agent_id=agent_id,
        limit=limit,
    )
    return {"executions": rows, "total": len(rows)}


@router.get("/ergo/executions/{execution_id}", summary="Inspect a single Amazon Ergo agent execution")
async def get_ergo_execution(
    execution_id: str,
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    rt = get_orchestrator().ergo_runtime
    rec = rt.get_execution(
        execution_id,
        user_id=current_user.get("sub") or "",
        organization_id=current_user.get("org_id") or "",
        role=current_user.get("role", "developer"),
    )
    if not rec:
        raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found.")
    return rec.to_dict()


@router.post("/ergo/executions/{execution_id}/approve", summary="Approve a pending high-impact tool step (admin only)")
async def approve_ergo_execution(
    execution_id: str,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    rt = get_orchestrator().ergo_runtime
    try:
        rec = await rt.approve_execution(
            execution_id,
            approver_id=admin.get("sub") or admin.get("email") or "admin",
            organization_id=admin.get("org_id") or "",
            approver_role=admin.get("role", "admin"),
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    res = rec.to_dict()
    _record_ergo_usage(admin, res)
    return res


@router.post("/ergo/executions/{execution_id}/reject", summary="Reject a pending high-impact tool step (admin only)")
async def reject_ergo_execution(
    execution_id: str,
    body: ErgoRejectRequest = ErgoRejectRequest(),
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    rt = get_orchestrator().ergo_runtime
    try:
        rec = await rt.reject_execution(
            execution_id,
            approver_id=admin.get("sub") or admin.get("email") or "admin",
            organization_id=admin.get("org_id") or "",
            approver_role=admin.get("role", "admin"),
            reason=body.reason,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return rec.to_dict()


@router.post("/ergo/executions/{execution_id}/cancel", summary="Cancel an active or awaiting Amazon Ergo execution")
async def cancel_ergo_execution(
    execution_id: str,
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    rt = get_orchestrator().ergo_runtime
    try:
        rec = rt.cancel_execution(
            execution_id,
            user_id=current_user.get("sub") or "",
            organization_id=current_user.get("org_id") or "",
            role=current_user.get("role", "developer"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return rec.to_dict()


@router.post("/{agent_name}/pause", summary="Pause an agent (admin only)")
async def pause_agent(agent_name: str, admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Pause a specific agent in MasterOrchestrator. Admin only."""
    if agent_name not in AGENT_DESCRIPTIONS:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_name}' not found.")
    get_orchestrator().pause_agent(agent_name)
    logger.warning(f"Agent '{agent_name}' paused by admin {admin.get('email', '?')}")
    return {"agent": agent_name, "status": "paused", "message": "Agent paused."}


@router.post("/{agent_name}/resume", summary="Resume a paused agent (admin only)")
async def resume_agent(agent_name: str, admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Resume a paused agent in MasterOrchestrator. Admin only."""
    if agent_name not in AGENT_DESCRIPTIONS:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_name}' not found.")
    get_orchestrator().resume_agent(agent_name)
    logger.info(f"Agent '{agent_name}' resumed by admin {admin.get('email', '?')}")
    return {"agent": agent_name, "status": "idle", "message": "Agent resumed."}


@router.post("/emergency-stop", summary="Trigger emergency stop (admin only)")
async def emergency_stop(reason: str = "Manual admin stop.", admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Immediately halt all agent actions. Requires admin role."""
    get_governor().trigger_emergency_stop(reason)
    logger.critical(f"Emergency stop triggered by {admin.get('email', '?')}: {reason}")
    return {"emergency_stop": True, "reason": reason}


@router.post("/emergency-stop/clear", summary="Clear emergency stop (admin only)")
async def clear_emergency_stop(override_token: str, admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Clear the emergency stop with admin override token."""
    success = get_governor().clear_emergency_stop(override_token)
    if not success:
        raise HTTPException(status_code=403, detail="Invalid override token.")
    return {"emergency_stop": False, "cleared_by": admin.get("email", "?")}
