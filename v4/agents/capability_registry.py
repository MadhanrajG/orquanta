"""
OrQuanta Agent Capability Registry
==================================

Tracks every autonomous agent's real capabilities, execution prerequisites,
offline readiness, deterministic fallback paths, and live runtime state.
Never reports an agent as LLM-capable when neither a local nor remote model
is available.
"""
from __future__ import annotations

from typing import Any


AGENT_SPECIFICATIONS: dict[str, dict[str, Any]] = {
    "master_orchestrator": {
        "display_name": "MasterOrchestrator",
        "role": "Goal validation, classification, task decomposition, dispatch & synthesis",
        "trigger": "POST /api/v1/goals or Vero corrective goal injection",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": [
            "goal_validation",
            "goal_classification",
            "deterministic_task_decomposition",
            "governor_policy_check",
            "pipeline_job_submission",
            "memory_event_persistence",
        ],
        "llm_dependent_capabilities": [
            "arbitrary_open_ended_nl_synthesis",
            "unstructured_replanning",
        ],
        "authoritative_side_effect": "Creates GoalExecution records, dispatches specialist agents, submits compute jobs via pipeline.submit_job().",
    },
    "scheduler_agent": {
        "display_name": "SchedulerAgent",
        "role": "GPU job priority scoring, best-fit bin packing, preemption",
        "trigger": "Orchestrator task dispatch or direct scheduling operations",
        "offline_capable": True,
        "requires_llm": "none",
        "deterministic_capabilities": [
            "priority_scoring",
            "best_fit_bin_packing",
            "queue_management",
            "preemption_and_requeue",
        ],
        "llm_dependent_capabilities": [],
        "authoritative_side_effect": "Updates GPU bin allocations and job queue ordering.",
    },
    "cost_optimizer_agent": {
        "display_name": "CostOptimizerAgent",
        "role": "Spot price comparison, budget tracking, exponential-smoothing cost forecasting",
        "trigger": "Orchestrator task dispatch, /api/v1/metrics/cost/dashboard, background price poll",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": [
            "exponential_smoothing_cost_forecast",
            "budget_alert_tracking",
            "reference_catalog_comparison",
        ],
        "llm_dependent_capabilities": ["narrative_switching_rationale"],
        "authoritative_side_effect": "Evaluates cost options and triggers over-budget alerts.",
    },
    "healing_agent": {
        "display_name": "HealingAgent",
        "role": "Z-score telemetry anomaly detection, OOM threshold rules, restart backoff",
        "trigger": "Orchestrator monitor_job or background monitoring loop",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": [
            "rolling_z_score_anomaly_detection",
            "oom_threshold_detection",
            "restart_backoff_tracking",
        ],
        "llm_dependent_capabilities": ["root_cause_nl_diagnosis"],
        "authoritative_side_effect": "Tracks monitored instances, flags anomalies, triggers self-heal playbook.",
    },
    "forecast_agent": {
        "display_name": "ForecastAgent",
        "role": "GPU demand forecasting and hourly capacity trend projection",
        "trigger": "Orchestrator run_forecast, GET /api/v1/metrics/forecast, scheduled forecast loop",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": [
            "hourly_demand_accumulation",
            "additive_seasonal_statistical_forecast",
        ],
        "llm_dependent_capabilities": ["narrative_capacity_advice"],
        "authoritative_side_effect": "Maintains _last_forecast capacity report.",
    },
    "vero_agent": {
        "display_name": "Vero Meta-Agent",
        "role": "Multi-agent KPI scoring, oversight loop, corrective goal checks",
        "trigger": "Background 15s/60s/300s oversight loops, /api/v1/vero/status",
        "offline_capable": True,
        "requires_llm": "none",
        "deterministic_capabilities": [
            "agent_kpi_scoring",
            "corrective_goal_injection",
            "user_analytics_aggregation",
        ],
        "llm_dependent_capabilities": [],
        "authoritative_side_effect": "Produces VeroReport and logs oversight decisions.",
    },
    "self_improvement_engine": {
        "display_name": "SelfImprovementEngine",
        "role": "Telemetry tracking for reasoning success rate & prompt latency",
        "trigger": "Post-goal reflection callback in MasterOrchestrator",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": [
            "success_rate_and_latency_accounting",
            "outcome_reflection_logging",
        ],
        "llm_dependent_capabilities": ["llm_prompt_rewrite"],
        "authoritative_side_effect": "Tracks agent performance telemetry across goals.",
    },
    "audit_agent": {
        "display_name": "AuditAgent & SafetyGovernor",
        "role": "HMAC-signed audit event logging, daily spend cap enforcement, emergency stop",
        "trigger": "Every orchestrator action, policy enforcement boundary, /api/v1/audit",
        "offline_capable": True,
        "requires_llm": "none",
        "deterministic_capabilities": [
            "hmac_audit_logging",
            "daily_spend_cap_enforcement",
            "emergency_stop_kill_switch",
        ],
        "llm_dependent_capabilities": [],
        "authoritative_side_effect": "Blocks over-budget/emergency actions and appends tamper-evident audit entries.",
    },
    "ergo_software_engineering": {
        "display_name": "Ergo Software Engineering Agent",
        "role": "Scoped repo inspection, test verification & approval-gated patch proposals",
        "trigger": "POST /api/v1/agents/ergo/execute (agent_id=software_engineering)",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": ["workspace_tree_snapshot", "sandboxed_file_read", "scoped_pytest_execution"],
        "llm_dependent_capabilities": ["multi_step_root_cause_analysis", "unified_diff_synthesis"],
        "authoritative_side_effect": "Stages approval-gated unified diffs; never silently modifies files or pushes git.",
    },
    "ergo_devops_infrastructure": {
        "display_name": "Ergo DevOps & Infrastructure Agent",
        "role": "Platform DB/Redis/Celery diagnostics, audit triage & remediation planning",
        "trigger": "POST /api/v1/agents/ergo/execute (agent_id=devops_infrastructure)",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": ["dependency_probes", "audit_log_triage", "bedrock_control_plane_probe"],
        "llm_dependent_capabilities": ["incident_root_cause_synthesis", "rollback_remediation_planning"],
        "authoritative_side_effect": "Produces incident reports and approval-gated remediation plans.",
    },
    "ergo_gpu_operations": {
        "display_name": "Ergo GPU Operations Agent",
        "role": "Failed GPU job analysis, VRAM cluster sizing & spot cost optimization",
        "trigger": "POST /api/v1/agents/ergo/execute (agent_id=gpu_operations)",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": ["tenant_job_inspection", "vram_compatibility_math", "spot_price_comparison"],
        "llm_dependent_capabilities": ["gpu_sizing_rationale", "pipeline_job_proposal"],
        "authoritative_side_effect": "Recommends configs; delegates actual provisioning strictly to JobPipeline.",
    },
    "ergo_workflow_automation": {
        "display_name": "Ergo Enterprise Workflow Agent",
        "role": "Natural-language multi-step operational workflows with governance gates",
        "trigger": "POST /api/v1/agents/ergo/execute (agent_id=workflow_automation)",
        "offline_capable": True,
        "requires_llm": "optional",
        "deterministic_capabilities": ["schedule_webhook_inventory", "knowledge_base_search", "diagnostic_step_dispatch"],
        "llm_dependent_capabilities": ["nl_workflow_dag_synthesis"],
        "authoritative_side_effect": "Executes approved diagnostic workflows and stages approval-gated mutations.",
    },
}


def build_agent_capability_report() -> dict[str, Any]:
    """Combine static capability specs with real runtime inference/agent state."""
    from .master_orchestrator import get_orchestrator
    from .safety_governor import get_governor
    from ..system.capabilities import get_system_capabilities

    caps = get_system_capabilities()
    orchestrator = get_orchestrator()
    governor = get_governor()
    statuses = orchestrator.get_agent_statuses()

    llm_available = caps["inference_status"] in (
        "local_inference_available",
        "remote_inference_available",
    )

    items: list[dict[str, Any]] = []
    for key, spec in AGENT_SPECIFICATIONS.items():
        if key == "master_orchestrator":
            live_status = "paused" if governor.is_stopped else (
                "acting" if any(v in ("acting", "thinking") for v in statuses.values()) else "idle"
            )
        else:
            live_status = "halted" if governor.is_stopped else statuses.get(key, "idle")

        requires_llm = spec["requires_llm"]
        if governor.is_stopped and key != "audit_agent":
            mode = "halted_by_emergency_stop"
            available_now = False
        elif llm_available:
            mode = "llm_and_deterministic"
            available_now = True
        elif spec["offline_capable"] and requires_llm != "required":
            mode = "offline_deterministic"
            available_now = True
        else:
            mode = "blocked_missing_llm"
            available_now = False

        items.append({
            "agent": key,
            **spec,
            "live_status": live_status,
            "execution_mode": mode,
            "available_now": available_now,
            "llm_backed_now": llm_available,
        })

    return {
        "inference_status": caps["inference_status"],
        "inference_summary": caps["inference_summary"],
        "emergency_stop_active": governor.is_stopped,
        "offline_agents_ready": sum(1 for a in items if a["available_now"]),
        "total_agents": len(items),
        "agents": items,
    }
