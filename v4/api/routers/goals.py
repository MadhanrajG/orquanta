"""OrQuanta Agentic v1.0  -  Goals Router (POST /api/v1/goals)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from ..middleware.auth import get_current_user, require_admin
from ..middleware.rate_limit import rate_limit_dependency
from ..models.schemas import GoalSubmitRequest
from ...agents.master_orchestrator import MasterOrchestrator, get_orchestrator

logger = logging.getLogger("orquanta.routers.goals")
router = APIRouter(prefix="/api/v1/goals", tags=["Goals"])


@router.post(
    "",
    response_model=dict,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a natural-language goal",
    description=(
        "Submit a natural-language goal to the MasterOrchestrator. "
        "The orchestrator will decompose it into tasks and assign them to specialist agents. "
        "Returns a goal_id for polling status."
    ),
)
@router.post(
    "/",
    response_model=dict,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a natural-language goal",
    description=(
        "Submit a natural-language goal to the MasterOrchestrator. "
        "The orchestrator will decompose it into tasks and assign them to specialist agents. "
        "Returns a goal_id for polling status."
    ),
)
async def submit_goal(
    request: GoalSubmitRequest,
    user: dict = Depends(get_current_user),
    _: None = Depends(rate_limit_dependency),
) -> dict[str, Any]:
    """Submit a natural-language goal for autonomous agent execution."""
    orchestrator = get_orchestrator()
    try:
        goal_id = await orchestrator.submit_goal(
            raw_text=request.raw_text,
            user_id=user["sub"],
            budget_usd=getattr(request, "budget_usd", None),
            organization_id=user.get("org_id"),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))

    logger.info(f"Goal submitted: {goal_id} by user {user.get('email', '?')}")
    
    return {
        "goal_id": goal_id,
        "status": "accepted",
        "message": "Goal accepted. Agents are working on it.",
        "polling_url": f"/api/v1/goals/{goal_id}",
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get(
    "/{goal_id}",
    response_model=dict,
    summary="Get goal execution status",
)
async def get_goal(
    goal_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Get the current status and execution plan of a submitted goal."""
    orchestrator = get_orchestrator()
    goal = orchestrator.get_goal_status(goal_id)

    if not goal:
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")

    # Ownership & tenant isolation: superadmin is global; tenant admin/member
    # cannot cross organization boundaries, and members only view their own goals.
    caller_role = user.get("role", "developer")
    caller_org = user.get("org_id")
    goal_org = goal.get("organization_id")
    if caller_role != "superadmin":
        if goal_org and caller_org and goal_org != caller_org:
            raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")
        if caller_role != "admin" and goal.get("user_id") != user["sub"]:
            raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")

    return goal


@router.get("")
@router.get(
    "/",
    response_model=dict,
    summary="List all goals for current user",
)
async def list_goals(
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """List all goals submitted by the current user (scoped to organization)."""
    orchestrator = get_orchestrator()
    caller_org = user.get("org_id")
    goals = orchestrator.get_all_goals(user_id=user["sub"])
    if caller_org:
        goals = [g for g in goals if not g.get("organization_id") or g.get("organization_id") == caller_org]
    return {
        "goals": goals,
        "total": len(goals),
    }


@router.get(
    "/{goal_id}/reasoning",
    response_model=dict,
    summary="Get full ReAct reasoning log for a goal",
)
async def get_reasoning_log(
    goal_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the full step-by-step ReAct reasoning log for a goal execution."""
    orchestrator = get_orchestrator()
    goal = orchestrator.get_goal_status(goal_id)

    if not goal:
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")

    # Ownership check  -  admins see all goals, users see only their own
    if user.get("role") != "admin" and goal.get("user_id") != user["sub"]:
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")

    log = orchestrator.get_reasoning_log(goal_id)
    return {
        "goal_id": goal_id,
        "reasoning_steps": len(log),
        "log": log,
    }


@router.get(
    "/{goal_id}/trace",
    response_model=dict,
    summary="Get inspectable multi-agent execution trace for a goal",
)
async def get_execution_trace(
    goal_id: str,
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Return every specialist agent invocation, inputs, outputs, timing, and effect on the resulting job."""
    orchestrator = get_orchestrator()
    goal = orchestrator.get_goal_status(goal_id)
    if not goal:
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")
    if user.get("role") != "admin" and goal.get("user_id") != user["sub"]:
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")
    trace = goal.get("agent_trace") or []
    return {
        "goal_id": goal_id,
        "status": goal.get("status"),
        "approval_required": bool(goal.get("approval_required")),
        "pending_approval": goal.get("pending_approval"),
        "invocations": len(trace),
        "agents_participated": list(dict.fromkeys(e.get("agent") for e in trace)),
        "trace": trace,
    }


@router.post(
    "/{goal_id}/approve",
    response_model=dict,
    summary="Approve an awaiting_approval goal (admin only)",
)
async def approve_goal(
    goal_id: str,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Human admin approval gate allowing a high-cost or policy-gated goal to proceed to job submission."""
    orchestrator = get_orchestrator()
    res = await orchestrator.approve_goal(goal_id, approver=admin.get("email", admin.get("sub", "admin")))
    if res.get("error") == "goal_not_found":
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")
    if res.get("error") == "not_awaiting_approval":
        raise HTTPException(status_code=409, detail=f"Goal '{goal_id}' is in status '{res.get('status')}', not awaiting_approval.")
    return res


@router.post(
    "/{goal_id}/reject",
    response_model=dict,
    summary="Reject an awaiting_approval goal (admin only)",
)
async def reject_goal(
    goal_id: str,
    reason: str = "Rejected by admin.",
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Permanently reject an awaiting_approval goal so no job is dispatched."""
    orchestrator = get_orchestrator()
    res = await orchestrator.reject_goal(goal_id, approver=admin.get("email", admin.get("sub", "admin")), reason=reason)
    if res.get("error") == "goal_not_found":
        raise HTTPException(status_code=404, detail=f"Goal '{goal_id}' not found.")
    if res.get("error") == "not_awaiting_approval":
        raise HTTPException(status_code=409, detail=f"Goal '{goal_id}' is in status '{res.get('status')}', not awaiting_approval.")
    return res
