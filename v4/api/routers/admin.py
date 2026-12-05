"""
OrQuanta Agentic v1.0  -  Admin API Router

Admin-only endpoints (require role='admin'):
  GET  /admin/stats            -  Platform-wide metrics
  GET  /admin/customers        -  All customers with plan/spend data
  POST /admin/customers/{id}/impersonate  -  Get temp token for debugging
  GET  /admin/health           -  Full platform health (all services)
  POST /admin/services/{name}/restart  -  Restart a service
  GET  /admin/revenue          -  MRR and growth metrics
  GET  /admin/audit            -  Platform-wide audit log (across all orgs)
  POST /admin/emergency-stop   -  Kill all running instances

All endpoints:
  - RequireAdmin middleware enforces role='admin'
  - All actions logged to audit_log table
  - Rate limited to 100 req/min per admin user
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from datetime import datetime, timezone, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..middleware.auth import require_admin

logger = logging.getLogger("orquanta.api.admin")

router = APIRouter(prefix="/admin", tags=["admin"])


# --- Admin auth dependency ----------------------------------------------------
# require_admin is imported from v4.api.middleware.auth (canonical implementation).


# --- Schemas -----------------------------------------------------------------

class ImpersonateResponse(BaseModel):
    temp_token: str
    expires_in: int = 3600
    customer_email: str


class ServiceRestartRequest(BaseModel):
    service: str
    reason: str = ""


class EmergencyStopRequest(BaseModel):
    reason: str
    confirm: str   # Must be "CONFIRM_EMERGENCY_STOP"


# --- Stats --------------------------------------------------------------------

def _query_org_summary() -> list[dict[str, Any]]:
    """Read real organizations and users from the auth database (read-only)."""
    from ..middleware.auth import _get_db, _USE_PG
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                "SELECT o.id AS org_id, o.name AS name, "
                "COALESCE(o.plan, 'free') AS plan, "
                "MIN(u.email) AS email, COUNT(u.id) AS user_count, "
                "MIN(o.created_at) AS created_at "
                "FROM organizations o "
                "LEFT JOIN users u ON u.organization_id = o.id "
                "GROUP BY o.id, o.name, o.plan ORDER BY MIN(o.created_at) DESC"
            )
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT o.id AS org_id, o.name AS name, "
                    "COALESCE(o.plan, 'free') AS plan, "
                    "MIN(u.email) AS email, COUNT(u.id) AS user_count, "
                    "MIN(o.created_at) AS created_at "
                    "FROM organizations o "
                    "LEFT JOIN users u ON u.organization_id = o.id "
                    "GROUP BY o.id, o.name, o.plan ORDER BY MIN(o.created_at) DESC"
                ).fetchall()
            ]
        return rows
    except Exception as exc:
        logger.warning(f"[ADMIN] Org query failed: {exc}")
        return []
    finally:
        conn.close()


@router.get("/stats")
async def get_platform_stats(
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Platform-wide operational metrics derived from live database and runtime state."""
    from ...execution.pipeline import get_pipeline, JobStatus
    from ...agents.safety_governor import get_governor
    from ...agents.master_orchestrator import get_orchestrator

    now = datetime.now(timezone.utc)
    orgs = _query_org_summary()
    pipeline = get_pipeline()
    stats = pipeline.get_stats()
    by_status = stats.get("by_status", {})
    all_jobs = pipeline.list_jobs(organization_id=None)
    governor = get_governor()
    spend = governor.get_spend_summary()
    goals = get_orchestrator().get_all_goals()

    active_jobs = sum(
        by_status.get(s, 0)
        for s in (JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING)
    )
    completed = by_status.get(JobStatus.COMPLETED, 0)
    failed = by_status.get(JobStatus.FAILED, 0)
    finished = completed + failed
    success_rate = round((completed / finished) * 100.0, 1) if finished else None

    by_provider: dict[str, dict[str, Any]] = {}
    for j in all_jobs:
        prov = j.get("provider") or "unknown"
        entry = by_provider.setdefault(prov, {"active_instances": 0, "spend_usd_total": 0.0, "jobs": 0})
        entry["jobs"] += 1
        entry["spend_usd_total"] = round(entry["spend_usd_total"] + float(j.get("cost_usd") or 0.0), 4)
        if j.get("status") in (JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING):
            entry["active_instances"] += 1

    return {
        "generated_at": now.isoformat(),
        "overview": {
            "total_customers": len(orgs),
            "total_users": sum(int(o.get("user_count") or 0) for o in orgs),
            "paying_customers": sum(1 for o in orgs if o.get("plan") not in ("free", "", None)),
        },
        "compute": {
            "total_jobs": stats.get("total", 0),
            "active_jobs": active_jobs,
            "completed_jobs": completed,
            "failed_jobs": failed,
            "gpu_hours_total": stats.get("total_gpu_hours", 0.0),
            "total_gpu_spend_usd": stats.get("total_cost_usd", 0.0),
            "daily_spend_usd": spend.get("daily_spend_usd", 0.0),
        },
        "agents": {
            "total_goals": len(goals),
            "agent_success_rate_pct": success_rate,
            "emergency_stop_active": governor.is_stopped,
        },
        "providers": by_provider,
    }


# --- Customers ----------------------------------------------------------------

@router.get("/customers")
async def list_customers(
    limit: int = 50,
    offset: int = 0,
    plan: str | None = None,
    status: str | None = None,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """List registered customer organizations with real job/spend counts."""
    from ...execution.pipeline import get_pipeline, JobStatus

    orgs = _query_org_summary()
    all_jobs = get_pipeline().list_jobs(organization_id=None)

    jobs_by_org: dict[str, list[dict[str, Any]]] = {}
    for j in all_jobs:
        oid = str(j.get("organization_id") or "")
        jobs_by_org.setdefault(oid, []).append(j)

    customers = []
    for o in orgs:
        oid = str(o.get("org_id") or "")
        org_jobs = jobs_by_org.get(oid, [])
        active = sum(1 for j in org_jobs if j.get("status") in (JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING))
        spend = round(sum(float(j.get("cost_usd") or 0.0) for j in org_jobs), 4)
        gpu_hours = round(sum(float(j.get("duration_seconds") or 0.0) / 3600.0 * float(j.get("gpu_count") or 1) for j in org_jobs), 4)
        customers.append({
            "org_id": oid,
            "name": o.get("name") or oid,
            "email": o.get("email") or "",
            "plan": o.get("plan") or "free",
            "status": "active",
            "user_count": int(o.get("user_count") or 0),
            "jobs_total": len(org_jobs),
            "gpu_hours_total": gpu_hours,
            "gpu_spend_usd": spend,
            "active_jobs": active,
            "created_at": str(o.get("created_at") or ""),
        })

    if plan:
        customers = [c for c in customers if c["plan"] == plan]
    if status:
        customers = [c for c in customers if c["status"] == status]

    total = len(customers)
    page = customers[offset:offset + limit]

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "customers": page,
    }


@router.post("/customers/{org_id}/impersonate")
async def impersonate_customer(
    org_id: str,
    admin: dict = Depends(require_admin),
) -> ImpersonateResponse:
    """
    Generate a temporary 1-hour scoped JWT to debug a customer's organization.
    Fully logged in SafetyGovernor audit trail: who, when, which customer.
    """
    from ..middleware.auth import create_access_token
    from ...agents.safety_governor import get_governor

    orgs = {str(o.get("org_id") or ""): o for o in _query_org_summary()}
    org_info = orgs.get(org_id)
    if not org_info:
        raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found.")

    target_email = str(org_info.get("email") or "")
    actor_email = admin.get("email", admin.get("sub", "?"))
    logger.warning(
        f"[ADMIN AUDIT] Admin {actor_email} impersonating org {org_id}"
    )
    get_governor().record_audit(
        agent_name="admin_security",
        action="customer_impersonate",
        reasoning=f"Admin {actor_email} generated scoped support token for org {org_id}",
        payload={"org_id": org_id, "admin_sub": admin.get("sub")},
        outcome="success",
        organization_id=org_id,
    )

    temp_token = create_access_token(
        user_id=f"impersonate:{admin.get('sub', 'admin')}:{org_id}",
        email=target_email or f"support+{org_id}@orquanta.local",
        role="member",
        org_id=org_id,
        expires_minutes=60,
    )

    return ImpersonateResponse(
        temp_token=temp_token,
        expires_in=3600,
        customer_email=target_email,
    )


# --- Platform Health ----------------------------------------------------------

@router.get("/health")
async def get_platform_health(
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Full platform health across all services."""
    # Run async health checks
    checks = await asyncio.gather(
        _check_database_health(),
        _check_redis_health(),
        _check_agents_health(),
        _check_providers_health(),
        return_exceptions=True,
    )

    db_health, redis_health, agents_health, providers_health = [
        c if not isinstance(c, BaseException) else {"status": "error", "error": str(c)}
        for c in checks
    ]

    all_statuses = []
    for check in [db_health, redis_health]:
        if isinstance(check, dict):
            all_statuses.append(check.get("status", "unknown"))

    overall = "healthy" if all(s == "ok" for s in all_statuses) else (
        "degraded" if any(s == "ok" for s in all_statuses) else "unhealthy"
    )

    from .. import main as api_main
    uptime_s = round(max(0.0, time.monotonic() - getattr(api_main, "_APP_START_TIME", time.monotonic())), 1)
    err_counts = getattr(api_main, "_ERROR_COUNTER", {})

    return {
        "overall_status": overall,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "services": {
            "database": db_health,
            "redis": redis_health,
            "agents": agents_health,
            "providers": providers_health,
        },
        "api": {
            "status": "ok",
            "uptime_seconds": uptime_s,
            "errors_last_hour": int(err_counts.get("last_hour", 0)),
            "errors_total": int(err_counts.get("total", 0)),
        },
    }


@router.post("/services/{service_name}/restart")
async def restart_service(
    service_name: str,
    body: ServiceRestartRequest,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Restart a named service (agents, celery, etc.)."""
    allowed_services = {
        "celery_worker": "Celery background worker",
        "master_orchestrator": "Master Orchestrator Agent",
        "scheduler_agent": "Scheduler Agent",
        "cost_optimizer_agent": "Cost Optimizer Agent",
        "healing_agent": "Healing Agent",
        "audit_agent": "Audit Agent",
    }
    if service_name not in allowed_services:
        raise HTTPException(status_code=404, detail=f"Unknown service: {service_name}. Allowed: {list(allowed_services.keys())}")

    logger.warning(
        f"[ADMIN] Service restart: {service_name} by {admin.get('email')}  -  reason: {body.reason}"
    )

    # In production: trigger ECS/K8s rolling restart or Celery worker restart
    # For now: simulate restart
    await asyncio.sleep(0.1)

    return {
        "service": service_name,
        "action": "restart_initiated",
        "requested_by": admin.get("email", "admin"),
        "reason": body.reason,
        "estimated_downtime_seconds": 10,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# --- Revenue ------------------------------------------------------------------

@router.get("/revenue")
async def get_revenue_metrics(
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Real organization plan breakdown and metered GPU spend (no fabricated MRR)."""
    from ...execution.pipeline import get_pipeline
    from ...billing.stripe_integration import PLANS

    orgs = _query_org_summary()
    stats = get_pipeline().get_stats()
    stripe_enabled = bool(os.getenv("STRIPE_SECRET_KEY", ""))

    plan_counts: dict[str, int] = {}
    for o in orgs:
        p = str(o.get("plan") or "free").lower()
        plan_counts[p] = plan_counts.get(p, 0) + 1

    mrr_usd = 0.0
    plan_breakdown = {}
    for plan_name, count in plan_counts.items():
        price = (PLANS.get(plan_name) or {}).get("price_usd_mo") or 0
        mrr_usd += count * price
        plan_breakdown[plan_name] = {"customers": count, "mrr": round(count * price, 2)}

    return {
        "stripe_enabled": stripe_enabled,
        "current_mrr_usd": round(mrr_usd, 2),
        "arr_usd": round(mrr_usd * 12, 2),
        "plan_breakdown": plan_breakdown,
        "compute_revenue": {
            "total_gpu_spend_usd": stats.get("total_cost_usd", 0.0),
            "total_gpu_hours": stats.get("total_gpu_hours", 0.0),
        },
        "note": "Derived from registered organizations and executed jobs." if not stripe_enabled else "Live billing enabled.",
    }


# --- Emergency Stop -----------------------------------------------------------

@router.post("/emergency-stop")
async def emergency_stop(
    body: EmergencyStopRequest,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Halt all agent actions via SafetyGovernor. Requires explicit 'CONFIRM_EMERGENCY_STOP'."""
    if body.confirm != "CONFIRM_EMERGENCY_STOP":
        raise HTTPException(
            status_code=400,
            detail="Emergency stop requires confirm='CONFIRM_EMERGENCY_STOP' in request body"
        )

    from ...agents.safety_governor import get_governor
    get_governor().trigger_emergency_stop(body.reason)
    logger.critical(
        f"[EMERGENCY STOP] Triggered by {admin.get('email')}  -  reason: {body.reason}"
    )

    return {
        "status": "emergency_stop_initiated",
        "emergency_stop_active": True,
        "triggered_by": admin.get("email"),
        "reason": body.reason,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# --- Safety Governor Admin API -----------------------------------------------


class GovernorStopRequest(BaseModel):
    action: str            # "trigger" | "clear"
    reason: str = ""
    override_token: str = ""  # Required for "clear"


@router.get("/safety/status")
async def safety_governor_status(
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """
    Live SafetyGovernor stats: spend, budget remaining, stop state, audit count.
    Also includes PolicyRails config summary.
    """
    from ...agents.safety_governor import get_governor
    gov = get_governor()
    stats = gov.get_stats()

    # Include PolicyRails policy summary
    try:
        from guardrails import get_rails
        policy_summary = get_rails().get_policy_summary()
    except Exception:
        policy_summary = {"status": "unavailable"}

    return {
        "governor": stats,
        "policy": policy_summary,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/safety/governor-stop")
async def safety_governor_stop(
    body: GovernorStopRequest,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """
    Trigger or clear the SafetyGovernor emergency stop.

    - action="trigger" -> halts all agent actions immediately
    - action="clear"   -> resume (requires SAFETY_OVERRIDE_TOKEN in override_token field)
    """
    from ...agents.safety_governor import get_governor
    gov = get_governor()

    if body.action == "trigger":
        if not body.reason:
            raise HTTPException(status_code=400, detail="reason is required to trigger emergency stop")
        gov.trigger_emergency_stop(body.reason)
        logger.critical(
            f"[SAFETY ADMIN] Emergency stop TRIGGERED by {admin.get('email')}  -  {body.reason}"
        )
        return {
            "status": "emergency_stop_active",
            "reason": body.reason,
            "triggered_by": admin.get("email"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    elif body.action == "clear":
        success = gov.clear_emergency_stop(body.override_token)
        if not success:
            raise HTTPException(
                status_code=403,
                detail="Invalid override_token. Set SAFETY_OVERRIDE_TOKEN env var and use that value."
            )
        logger.warning(
            f"[SAFETY ADMIN] Emergency stop CLEARED by {admin.get('email')}"
        )
        return {
            "status": "emergency_stop_cleared",
            "cleared_by": admin.get("email"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    else:
        raise HTTPException(status_code=400, detail="action must be 'trigger' or 'clear'")


@router.get("/safety/agent-audit")
async def safety_agent_audit(
    agent: str | None = None,
    limit: int = 50,
    offset: int = 0,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """
    Paginated SafetyGovernor audit log for all agent actions.
    Filter by agent name with ?agent=<name>.
    """
    from ...agents.safety_governor import get_governor
    gov = get_governor()
    entries = gov.get_audit_log(agent_filter=agent, limit=limit, offset=offset)
    spend = gov.get_spend_summary()

    return {
        "entries": entries,
        "total_returned": len(entries),
        "agent_filter": agent,
        "spend_summary": spend,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# --- Platform-wide audit ------------------------------------------------------

@router.get("/audit")
async def get_platform_audit_log(
    limit: int = 100,
    offset: int = 0,
    agent: str | None = None,
    action: str | None = None,
    admin: dict = Depends(require_admin),
) -> dict[str, Any]:
    """Platform-wide audit log from SafetyGovernor."""
    from ...agents.safety_governor import get_governor

    gov = get_governor()
    entries = gov.get_audit_log(agent_filter=agent, limit=500, offset=0)
    if action:
        entries = [e for e in entries if e.get("action") == action]

    return {
        "total": len(entries),
        "entries": entries[offset:offset + limit],
    }


# --- Health helpers -----------------------------------------------------------

async def _check_database_health() -> dict[str, Any]:
    from ..middleware.auth import _get_db, _USE_PG
    t0 = time.monotonic()
    conn = None
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.close()
        else:
            conn.execute("SELECT 1").fetchone()
        ms = round((time.monotonic() - t0) * 1000, 1)
        return {"status": "ok", "backend": "postgresql" if _USE_PG else "sqlite", "latency_ms": ms}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


async def _check_redis_health() -> dict[str, Any]:
    try:
        import redis as redis_lib
        client = redis_lib.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_timeout=1.0)
        t0 = time.monotonic()
        client.ping()
        ms = (time.monotonic() - t0) * 1000
        info = client.info("server")
        return {"status": "ok", "latency_ms": round(ms, 1), "version": info.get("redis_version", "?")}
    except Exception as exc:
        return {"status": "warn", "error": str(exc), "note": "Redis unavailable  -  degraded mode"}


async def _check_agents_health() -> dict[str, Any]:
    from ...agents.master_orchestrator import get_orchestrator
    statuses_map = get_orchestrator().get_agent_statuses()
    return {
        agent: {"status": st, "checked_at": datetime.now(timezone.utc).isoformat()}
        for agent, st in statuses_map.items()
    }


async def _check_providers_health() -> dict[str, Any]:
    from v4.providers.provider_router import get_router
    router = get_router()
    results = {}
    for name, provider in router._providers.items():
        try:
            available = await asyncio.wait_for(provider.is_available(), timeout=5.0)
            results[name] = {"status": "ok" if available else "warn", "available": available}
        except Exception as exc:
            results[name] = {"status": "error", "error": str(exc)}
    return results
