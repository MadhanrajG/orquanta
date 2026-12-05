"""OrQuanta Agentic v1.0  -  Metrics Router."""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter, Depends
from ..middleware.auth import get_current_user
from ...agents.tool_registry import ToolRegistry
from ...agents.scheduler_agent import get_scheduler
from ...agents.safety_governor import get_governor
from ...agents.cost_optimizer_agent import get_cost_optimizer
from ...agents.forecast_agent import get_forecast_agent

router = APIRouter(prefix="/api/v1/metrics", tags=["Metrics"])
_tools = ToolRegistry()


@router.get("")
@router.get("/", summary="Get platform-wide metrics")
async def get_platform_metrics(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return aggregated platform health and utilization metrics."""
    import os
    from ...execution.pipeline import get_pipeline, JobStatus

    scheduler = get_scheduler()
    governor = get_governor()
    pipeline = get_pipeline()
    queue = scheduler.get_queue_status()
    p_stats = pipeline.get_stats()
    by_status = p_stats.get("by_status", {})
    spend = governor.get_spend_summary()

    active_pipeline = sum(
        by_status.get(s, 0)
        for s in (JobStatus.QUEUED, JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING)
    )
    running_instances = sum(
        by_status.get(s, 0)
        for s in (JobStatus.PROVISIONING, JobStatus.BOOTING, JobStatus.RUNNING)
    )
    use_real_providers = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"

    return {
        "active_jobs": max(active_pipeline, queue.get("total_jobs", 0)),
        "total_active_jobs": max(active_pipeline, queue.get("total_jobs", 0)),
        "running_instances": running_instances,
        "queued_jobs": max(by_status.get(JobStatus.QUEUED, 0), queue.get("queued_jobs", 0)),
        "active_bins": queue.get("active_bins", 0),
        "jobs_by_status": by_status or queue.get("jobs_by_status", {}),
        "daily_spend_usd": spend["daily_spend_usd"],
        "total_spend_usd": p_stats.get("total_cost_usd", spend["daily_spend_usd"]),
        "daily_budget_remaining_usd": spend["remaining_usd"],
        "platform_utilization_pct": min(100.0, max(active_pipeline, queue.get("total_jobs", 0)) * 10),
        "provider_mode": "real_providers" if use_real_providers else "offline_mock_or_local",
        "emergency_stop_active": governor.is_stopped,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/gpu/{instance_id}", summary="Get GPU instance metrics")
async def get_gpu_metrics(instance_id: str, _: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Get real-time GPU telemetry for a specific instance."""
    return await _tools.get_gpu_metrics(instance_id)


@router.get("/spot-prices/{gpu_type}", summary="Get best spot prices for a GPU type")
async def get_spot_prices(gpu_type: str, _: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return cheapest spot prices across all providers for a GPU type."""
    prices = await _tools.get_all_spot_prices(gpu_type)
    return {"gpu_type": gpu_type, "prices": prices, "cheapest": prices[0] if prices else None}


@router.get("/cost/dashboard", summary="Get cost spend dashboard")
async def get_cost_dashboard(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return cost spend overview and provider comparison data."""
    cost = get_cost_optimizer()
    return {
        **cost.get_spend_dashboard(),
        "provider_comparison_h100": cost.get_provider_comparison("H100"),
        "provider_comparison_a100": cost.get_provider_comparison("A100"),
    }


@router.get("/forecast", summary="Get GPU demand forecast")
async def get_forecast(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return the latest GPU demand forecast."""
    forecast = get_forecast_agent()
    last = forecast.get_last_forecast()
    if not last or last.get("status") == "no_forecast_yet":
        last = await forecast.run_forecast(window_hours=24)
    return last


@router.get("/forecast/utilization", summary="Get current GPU utilization")
async def get_utilization(_: dict = Depends(get_current_user)) -> dict[str, Any]:
    """Return current tracked GPU utilization counts."""
    return get_forecast_agent().get_utilization()
