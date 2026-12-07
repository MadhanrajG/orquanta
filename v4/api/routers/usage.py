"""
OrQuanta Phase 1 — Usage API Router

Endpoints:
  GET    /api/v1/usage          Get usage records for the current user
  GET    /api/v1/usage/summary  Get aggregated usage summary

Auth: Bearer JWT required. User-level ownership enforced.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user
from ...database.workspace_persistence import (
    create_usage_record,
    list_usage_records,
    get_usage_summary,
)

logger = logging.getLogger("orquanta.api.usage")
router = APIRouter(prefix="/api/v1/usage", tags=["Usage"])


class UsageRecordResponse(BaseModel):
    id: str
    user_id: str
    organization_id: str
    project_id: str | None = None
    conversation_id: str | None = None
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_usd: float
    duration_ms: int | None = None
    status: str
    created_at: str


class UsageSummaryResponse(BaseModel):
    record_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    total_cost_usd: float


class UsageRecordCreateRequest(BaseModel):
    organization_id: str = Field(..., min_length=1, description="Organization ID")
    provider: str = Field(..., min_length=1, max_length=50, description="LLM provider")
    model: str = Field(..., min_length=1, max_length=100, description="Model used")
    input_tokens: int = Field(0, ge=0, description="Input token count")
    output_tokens: int = Field(0, ge=0, description="Output token count")
    total_tokens: int = Field(0, ge=0, description="Total token count")
    cost_usd: float = Field(0.0, ge=0, description="Cost in USD")
    duration_ms: int | None = Field(None, ge=0, description="Request duration in ms")
    status: str = Field("success", pattern="^(success|error|timeout)$", description="Request status")
    project_id: str | None = Field(None, description="Associated project ID")
    conversation_id: str | None = Field(None, description="Associated conversation ID")


@router.post("", response_model=UsageRecordResponse, status_code=201, summary="Record usage")
@router.post("/", response_model=UsageRecordResponse, status_code=201, summary="Record usage")
async def create_usage_record_endpoint(
    body: UsageRecordCreateRequest,
    user: dict = Depends(get_current_user),
):
    user_id = user["sub"]
    organization_id = user.get("org_id")
    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no organization.",
        )
    # Trusted server-side ownership: user_id and organization_id come from
    # the authenticated JWT, never from the client body. Client-submitted
    # organization_id/user_id are ignored to prevent usage fabrication.
    record = create_usage_record(
        user_id=user_id,
        organization_id=organization_id,
        provider=body.provider,
        model=body.model,
        input_tokens=body.input_tokens,
        output_tokens=body.output_tokens,
        total_tokens=body.total_tokens,
        cost_usd=body.cost_usd,
        duration_ms=body.duration_ms,
        status=body.status,
        project_id=body.project_id,
        conversation_id=body.conversation_id,
    )
    return UsageRecordResponse(**record)


def _scoped_org_id(user: dict, requested_org_id: str | None) -> str | None:
    """Enforce tenant isolation on usage queries (non-admins may only query their own org)."""
    caller_org = user.get("org_id")
    role = user.get("role", "developer")
    if requested_org_id:
        if role not in ("admin", "superadmin") and caller_org and requested_org_id != caller_org:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-organisation usage query denied.",
            )
        return requested_org_id
    return caller_org


@router.get("")
@router.get("/", response_model=list[UsageRecordResponse], summary="List usage records")
async def list_usage_endpoint(
    user: dict = Depends(get_current_user),
    organization_id: str | None = Query(None, description="Filter by organization"),
    project_id: str | None = Query(None, description="Filter by project"),
    limit: int = Query(100, ge=1, le=1000, description="Max records to return"),
):
    user_id = user["sub"]
    scoped_org = _scoped_org_id(user, organization_id)
    records = list_usage_records(
        user_id=user_id,
        organization_id=scoped_org,
        project_id=project_id,
        limit=limit,
    )
    return [UsageRecordResponse(**r) for r in records]


@router.get("/summary", response_model=UsageSummaryResponse, summary="Get usage summary")
async def usage_summary_endpoint(
    user: dict = Depends(get_current_user),
    organization_id: str | None = Query(None, description="Filter by organization"),
):
    user_id = user["sub"]
    scoped_org = _scoped_org_id(user, organization_id)
    summary = get_usage_summary(user_id=user_id, organization_id=scoped_org)
    return UsageSummaryResponse(**summary)


@router.get("/export", summary="Export tenant usage ledger as JSON or CSV")
async def export_usage_endpoint(
    user: dict = Depends(get_current_user),
    format: str = Query("json", pattern="^(json|csv)$"),
    organization_id: str | None = Query(None, description="Filter by organization"),
    limit: int = Query(500, ge=1, le=5000),
):
    import csv
    import io
    from fastapi.responses import Response

    scoped_org = _scoped_org_id(user, organization_id)
    records = list_usage_records(
        user_id=user["sub"],
        organization_id=scoped_org,
        limit=limit,
    )
    if format == "csv":
        buf = io.StringIO()
        fieldnames = [
            "id", "created_at", "organization_id", "user_id", "project_id",
            "provider", "model", "input_tokens", "output_tokens",
            "total_tokens", "cost_usd", "duration_ms", "status",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in records:
            writer.writerow(row)
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="orquanta-usage-ledger.csv"'},
        )
    return {"records": records, "total": len(records), "organization_id": scoped_org}


@router.get("/ledger", summary="List append-only idempotent metering ledger events")
async def list_metering_ledger_endpoint(
    user: dict = Depends(get_current_user),
    organization_id: str | None = Query(None, description="Filter by organization"),
    resource_type: str | None = Query(None, description="Filter by resource_type"),
    limit: int = Query(200, ge=1, le=1000),
):
    from ...database.persistence import list_metering_events

    scoped_org = _scoped_org_id(user, organization_id)
    if not scoped_org:
        return {"events": [], "total": 0, "organization_id": None}
    events = list_metering_events(scoped_org, resource_type=resource_type, limit=limit)
    return {"events": events, "total": len(events), "organization_id": scoped_org}


@router.get("/reconciliation", summary="Reconcile provider costs vs customer usage charges")
async def reconciliation_summary_endpoint(
    user: dict = Depends(get_current_user),
    organization_id: str | None = Query(None, description="Filter by organization"),
):
    from ...database.persistence import get_metering_reconciliation

    scoped_org = _scoped_org_id(user, organization_id)
    if not scoped_org:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Organization scope is required for billing reconciliation.",
        )
    rec = get_metering_reconciliation(scoped_org)
    # Attach real SafetyGovernor / subscription quota posture if available
    try:
        from ...agents.safety_governor import get_governor
        gov = get_governor()
        rec["daily_cap_usd"] = float(getattr(gov, "max_daily_spend_usd", 0.0) or 0.0)
    except Exception:
        pass
    return rec
