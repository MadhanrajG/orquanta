"""
OrQuanta Platform Assistant Router
==================================
Authenticated natural-language assistant grounded in live platform telemetry,
jobs, goals, usage records, agent statuses, and GPU spot prices.

Never fabricates metrics or job IDs.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..middleware.auth import get_current_user

logger = logging.getLogger("orquanta.api.assistant")

router = APIRouter(tags=["Assistant"])


class AssistantChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    model: str | None = None


def _build_platform_snapshot(user: dict[str, Any]) -> dict[str, Any]:
    """Gather real, tenant-scoped platform state for the authenticated caller."""
    from ...execution.pipeline import get_pipeline
    from ...agents.master_orchestrator import get_orchestrator
    from ...agents.safety_governor import get_governor
    from ...database.workspace_persistence import get_usage_summary

    user_id = user.get("sub", "")
    org_id = user.get("org_id")
    scope_org = None if user.get("role") == "admin" else org_id

    jobs = get_pipeline().list_jobs(organization_id=scope_org)
    goals = get_orchestrator().get_all_goals(user_id=None if user.get("role") == "admin" else user_id)
    agents = get_orchestrator().get_agent_statuses()
    spend = get_governor().get_spend_summary()
    usage = get_usage_summary(user_id=user_id, organization_id=org_id)

    active_jobs = [j for j in jobs if j.get("status") in ("queued", "provisioning", "booting", "running")]
    failed_jobs = [j for j in jobs if j.get("status") == "failed"]
    completed_jobs = [j for j in jobs if j.get("status") == "completed"]
    total_job_cost = round(sum(float(j.get("cost_usd") or 0.0) for j in jobs), 4)

    return {
        "total_jobs": len(jobs),
        "active_jobs": len(active_jobs),
        "completed_jobs": len(completed_jobs),
        "failed_jobs": len(failed_jobs),
        "recent_jobs": jobs[:5],
        "total_goals": len(goals),
        "agents": agents,
        "daily_spend_usd": spend.get("daily_spend_usd", 0.0),
        "daily_budget_remaining_usd": spend.get("remaining_usd", 0.0),
        "total_job_cost_usd": total_job_cost,
        "inference_usage": usage,
        "emergency_stop_active": get_governor().is_stopped,
    }


def _synthesize_grounded_reply(message: str, snap: dict[str, Any], listings: list[dict[str, Any]]) -> str:
    """Answer strictly from the live platform snapshot without inventing numbers."""
    q = message.lower()

    if any(k in q for k in ("cost", "spend", "budget", "usage", "bill", "token")):
        inf = snap["inference_usage"]
        return (
            f"**Live Spend & Usage Summary**\n\n"
            f"- **Today's governor spend:** `${snap['daily_spend_usd']:.2f}` "
            f"(remaining daily cap: `${snap['daily_budget_remaining_usd']:.2f}`)\n"
            f"- **Your GPU job spend:** `${snap['total_job_cost_usd']:.4f}` across `{snap['total_jobs']}` job(s)\n"
            f"- **Inference usage:** `{inf.get('total_tokens', 0):,}` tokens "
            f"(`${inf.get('total_cost_usd', 0.0):.4f}` across `{inf.get('record_count', 0)}` recorded calls)"
        )

    if any(k in q for k in ("fail", "error", "incident")):
        if snap["failed_jobs"] == 0:
            return f"You currently have **0 failed jobs** across `{snap['total_jobs']}` total jobs."
        details = "\n".join(
            f"- `{j['job_id']}` ({j.get('gpu_type', '?')} on {j.get('provider', '?')}): {j.get('error') or 'failed'}"
            for j in snap["recent_jobs"]
            if j.get("status") == "failed"
        )
        return f"Found **{snap['failed_jobs']} failed job(s)**:\n\n{details}"

    if any(k in q for k in ("price", "spot", "cheapest", "gpu", "h100", "a100", "provider")):
        if not listings:
            return "Live pricing cache has not returned any listings yet. Open **Live Pricing** (`/app/pricing`) to refresh."
        top = listings[:4]
        rows = "\n".join(
            f"- **{l.get('provider_label', l.get('provider'))}** — `{l.get('gpu_model')}` "
            f"(`{l.get('vram_gb')}GB` VRAM, `{l.get('region')}`) at `${l.get('price_per_hr', 0):.3f}/hr`"
            for l in top
        )
        return f"**Cheapest GPU Options Currently Listed**\n\n{rows}"

    if any(k in q for k in ("agent", "status", "health", "util", "job")):
        agent_lines = ", ".join(f"`{k}`: {v}" for k, v in snap["agents"].items())
        return (
            f"**Live Platform Status**\n\n"
            f"- **Jobs:** `{snap['active_jobs']}` active, `{snap['completed_jobs']}` completed, `{snap['failed_jobs']}` failed (`{snap['total_jobs']}` total)\n"
            f"- **Goals submitted:** `{snap['total_goals']}`\n"
            f"- **Emergency stop:** `{'ACTIVE' if snap['emergency_stop_active'] else 'inactive'}`\n"
            f"- **Agents:** {agent_lines}"
        )

    return (
        f"**Platform Snapshot**\n\n"
        f"- **Jobs:** `{snap['active_jobs']}` active / `{snap['total_jobs']}` total (`{snap['failed_jobs']}` failed)\n"
        f"- **Goals:** `{snap['total_goals']}` submitted\n"
        f"- **Daily spend:** `${snap['daily_spend_usd']:.2f}` (remaining: `${snap['daily_budget_remaining_usd']:.2f}`)\n\n"
        f"Ask about your **jobs**, **failed workloads**, **costs & tokens**, **agent statuses**, or **cheapest GPU spot prices**."
    )


async def _handle_chat(body: AssistantChatRequest, user: dict[str, Any]) -> dict[str, Any]:
    from .pricing import _get_listings

    snap = _build_platform_snapshot(user)
    try:
        listings = await _get_listings()
    except Exception:
        listings = []

    use_real = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
    mode = "telemetry"
    reply = ""

    if use_real:
        try:
            from ...inference.gateway import route_inference_request, MODEL_ROUTES
            target_model = body.model or next(iter(MODEL_ROUTES.keys()), "llama-3.1-8b-groq")
            system_ctx = (
                "You are the OrQuanta platform assistant. Answer concisely using ONLY these real metrics; "
                "never invent numbers or job IDs.\n"
                f"Metrics: active_jobs={snap['active_jobs']}, total_jobs={snap['total_jobs']}, "
                f"failed_jobs={snap['failed_jobs']}, goals={snap['total_goals']}, "
                f"daily_spend_usd={snap['daily_spend_usd']}, remaining_usd={snap['daily_budget_remaining_usd']}, "
                f"inference_usage={snap['inference_usage']}, agents={snap['agents']}."
            )
            res = await route_inference_request(
                model_id=target_model,
                messages=[
                    {"role": "system", "content": system_ctx},
                    {"role": "user", "content": body.message},
                ],
                max_tokens=384,
                temperature=0.3,
                tenant={
                    "user_id": user.get("sub", ""),
                    "org_id": user.get("org_id", ""),
                    "auth_method": user.get("auth_method", "jwt"),
                    "models": ["*"],
                    "spent_usd": 0.0,
                },
            )
            content = res.get("choices", [{}])[0].get("message", {}).get("content", "")
            if content and "[MOCK" not in content:
                reply = content
                mode = "llm"
        except Exception as exc:
            logger.debug(f"[Assistant] LLM synthesis fallback to telemetry: {exc}")

    if not reply:
        reply = _synthesize_grounded_reply(body.message, snap, listings)

    return {
        "reply": reply,
        "mode": mode,
        "snapshot": {
            "active_jobs": snap["active_jobs"],
            "total_jobs": snap["total_jobs"],
            "failed_jobs": snap["failed_jobs"],
            "daily_spend_usd": snap["daily_spend_usd"],
        },
    }


@router.post("/api/v1/assistant/chat", summary="Query live platform assistant")
async def assistant_chat_v1(
    body: AssistantChatRequest,
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    return await _handle_chat(body, current_user)


@router.post("/assistant/chat", summary="Query live platform assistant (compat alias)")
async def assistant_chat_compat(
    body: AssistantChatRequest,
    current_user: dict = Depends(get_current_user),
) -> dict[str, Any]:
    return await _handle_chat(body, current_user)
