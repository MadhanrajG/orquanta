"""OrQuanta Agentic v1.0  -  Audit Router."""
from __future__ import annotations
from typing import Any
from fastapi import APIRouter, Depends, Query
from ..middleware.auth import get_current_user, require_admin
from ...agents.safety_governor import get_governor

router = APIRouter(prefix="/api/v1/audit", tags=["Audit"])


@router.get("")
@router.get("/", summary="Get audit log (paginated)")
async def get_audit_log(
    agent: str | None = Query(None, description="Filter by agent name"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the audit trail of agent decisions and actions, scoped by tenant.

    Non-admin callers only receive audit entries belonging to their organization
    (plus untagged system-level entries). Admins see platform-wide entries.
    """
    governor = get_governor()
    is_admin = user.get("role") in ("admin", "superadmin")
    org_scope = None if is_admin else (user.get("org_id") or user.get("sub"))
    all_scoped = governor.get_audit_log(
        agent_filter=agent,
        limit=len(governor._audit_log) + 1,
        offset=0,
        organization_id=org_scope,
    )
    entries = all_scoped[offset : offset + limit]
    return {
        "entries": entries,
        "total": len(all_scoped),
        "offset": offset,
        "limit": limit,
        "filtered_by_agent": agent,
    }


@router.get("/spend", summary="Get spend summary (admin only)")
async def get_spend_summary(admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Return current platform spend summary against safety caps. Admin only."""
    return get_governor().get_spend_summary()


@router.get("/stats", summary="Get governor statistics")
async def get_governor_stats(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return Safety Governor statistics: total actions, spend, emergency stop status."""
    return get_governor().get_stats()


@router.get("/soc2", summary="SOC 2 control evidence (admin only)")
async def get_soc2_controls(admin: dict = Depends(require_admin)) -> dict[str, Any]:
    """Return evidence-based SOC 2 control status (admin only).

    Maps implemented engineering controls to the AICPA Trust Services Criteria.
    Verdicts are derived from concrete evidence and fail closed — this is an
    engineering-control snapshot, not a certification or audit opinion.
    """
    from ...compliance import soc2
    return soc2.evaluate()
