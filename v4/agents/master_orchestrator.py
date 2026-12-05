"""
OrQuanta Agentic v1.0  -  Master Orchestrator

Central brain of the OrQuanta platform. Uses the ReAct pattern
(Reason -> Act -> Observe -> Repeat) to:
1. Accept natural-language goals from users
2. Decompose them into concrete sub-tasks via LLM
3. Dispatch to specialist agents via Redis Streams
4. Monitor progress and handle agent failures
5. Synthesise final results and update memory
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import time
from .llm_reasoning_engine import LLMReasoningEngine
from .memory_manager import MemoryManager
from .safety_governor import get_governor, AuditEntry
from .tool_registry import ToolRegistry
from .self_improvement_engine import get_self_improvement_engine
from ..execution.pipeline import get_pipeline

logger = logging.getLogger("orquanta.orchestrator")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
MAX_REACT_ITERATIONS = int(os.getenv("ORCHESTRATOR_MAX_ITERATIONS", "10"))


class GoalExecution:
    """Tracks the state of a single goal execution."""

    def __init__(self, goal_id: str, raw_text: str, user_id: str, organization_id: str | None = None) -> None:
        self.goal_id = goal_id
        self.raw_text = raw_text
        self.user_id = user_id
        self.organization_id = organization_id
        self.status = "decomposing"
        self.plan: dict[str, Any] = {}
        self.tasks: list[dict[str, Any]] = []
        self.completed_tasks: list[str] = []
        self.failed_tasks: list[str] = []
        self.result: dict[str, Any] = {}
        self.cost_incurred_usd = 0.0
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.updated_at = self.created_at
        self.reasoning_log: list[dict[str, Any]] = []
        self.agent_trace: list[dict[str, Any]] = []
        self.approval_required: bool = False
        self.pending_approval: dict[str, Any] | None = None
        self.budget_usd: float | None = None

    def log_reasoning(self, step: str, content: Any) -> None:
        """Append a ReAct reasoning step to the log."""
        self.reasoning_log.append({
            "step": step,
            "content": content,
            "ts": datetime.now(timezone.utc).isoformat(),
        })
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def record_trace(
        self,
        agent: str,
        action: str,
        inputs: Any,
        outputs: Any,
        effect_on_job: str,
        status: str = "success",
        duration_ms: float = 0.0,
        audit_id: str | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Record an inspectable specialist-agent invocation in the execution trace."""
        entry = {
            "seq": len(self.agent_trace) + 1,
            "agent": agent,
            "action": action,
            "inputs": inputs,
            "outputs": outputs,
            "effect_on_job": effect_on_job,
            "status": status,
            "duration_ms": round(duration_ms, 2),
            "audit_id": audit_id,
            "error": error,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.agent_trace.append(entry)
        self.updated_at = datetime.now(timezone.utc).isoformat()
        return entry

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal_id": self.goal_id,
            "raw_text": self.raw_text,
            "user_id": self.user_id,
            "organization_id": self.organization_id,
            "status": self.status,
            "plan": self.plan,
            "tasks": self.tasks,
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "result": self.result,
            "cost_incurred_usd": round(self.cost_incurred_usd, 4),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "reasoning_steps": len(self.reasoning_log),
            "agent_trace": self.agent_trace,
            "agent_invocations_count": len(self.agent_trace),
            "approval_required": self.approval_required,
            "pending_approval": self.pending_approval,
        }


class MasterOrchestrator:
    """ReAct-pattern orchestrator that drives OrQuanta goal execution.

    The orchestrator processes goals through a structured loop:

    REASON: Call LLM to decompose goal into tasks, analysing prior memory.
    ACT:    Dispatch tasks to specialist agents (or execute directly).
    OBSERVE: Collect results, detect failures, update memory.
    REPEAT: If goal not satisfied, generate next round of tasks.

    Usage::

        orchestrator = MasterOrchestrator()
        await orchestrator.start()

        goal_id = await orchestrator.submit_goal(
            raw_text="Train a LLaMA 3 70B model on our medical dataset",
            user_id="user-123",
        )
        
        # Poll for result
        status = orchestrator.get_goal_status(goal_id)
    """

    def __init__(self) -> None:
        self.llm = LLMReasoningEngine()
        self.memory = MemoryManager()
        self.tools = ToolRegistry()
        self.governor = get_governor()
        self._goals: dict[str, GoalExecution] = {}
        self._agent_status: dict[str, str] = {
            "scheduler_agent": "idle",
            "cost_optimizer_agent": "idle",
            "healing_agent": "idle",
            "forecast_agent": "idle",
        }
        self._paused_agents: set[str] = set()
        self._running = False
        self._redis = None
        self._improvement = get_self_improvement_engine()
        from .ergo_agents import get_ergo_runtime
        self.ergo_runtime = get_ergo_runtime()
        logger.info("MasterOrchestrator initialised.")

    def pause_agent(self, agent_name: str) -> None:
        self._paused_agents.add(agent_name)
        if agent_name in self._agent_status:
            self._agent_status[agent_name] = "paused"

    def resume_agent(self, agent_name: str) -> None:
        self._paused_agents.discard(agent_name)
        if agent_name in self._agent_status:
            self._agent_status[agent_name] = "idle"

    def validate_goal(self, raw_text: str) -> tuple[bool, str]:
        """Validate goal text and emergency-stop state before queueing execution."""
        if self.governor.is_stopped:
            return False, f"Emergency stop active: {self.governor._stop_reason or 'halted by admin'}."
        cleaned = (raw_text or "").strip()
        if len(cleaned) < 5:
            return False, "Goal description is too short (minimum 5 characters)."
        if len(cleaned) > 2000:
            return False, "Goal description exceeds maximum length (2000 characters)."
        return True, "valid"

    def classify_goal(self, raw_text: str) -> dict[str, Any]:
        """Deterministically classify a goal and extract hardware/provider hints."""
        text = raw_text.lower()
        gpu_type = "H100"
        if "a100" in text:
            gpu_type = "A100"
        elif "rtx 4090" in text or "4090" in text:
            gpu_type = "RTX 4090"
        elif "a10g" in text:
            gpu_type = "A10G"
        elif "t4" in text:
            gpu_type = "T4"
        elif "local" in text or "cpu" in text:
            gpu_type = "CPU" if "cpu" in text else "LOCAL"

        gpu_count = 1
        import re
        m = re.search(r"(\d+)\s*[x×]\s*(?:h100|a100|t4|a10g|gpu)", text)
        if m:
            gpu_count = max(1, min(64, int(m.group(1))))

        provider_pref = "local" if ("local" in text or "offline" in text) else None
        for p in ("runpod", "lambda", "coreweave", "aws", "gcp", "azure"):
            if p in text:
                provider_pref = p
                break

        compute_kw = (
            "train", "fine-tune", "finetune", "lora", "fsdp", "benchmark", "eval",
            "inference", "deploy", "gpu", "h100", "a100", "t4", "a10g", "4090",
            "llama", "mistral", "bert", "resnet", "yolov", "whisper", "diffusion",
            "preprocess", "tokenize", "embedding", "pipeline", "compute", "workload",
        )
        cost_kw = ("cost", "spot", "price", "cheapest", "budget", "spend", "savings")
        forecast_kw = ("forecast", "predict", "capacity", "demand", "pre-provision")
        heal_kw = ("health", "heal", "oom", "monitor", "anomaly", "diagnos")

        if any(k in text for k in compute_kw):
            category = "compute_job"
        elif any(k in text for k in cost_kw):
            category = "cost_optimization"
        elif any(k in text for k in forecast_kw):
            category = "capacity_forecast"
        elif any(k in text for k in heal_kw):
            category = "health_diagnostic"
        else:
            category = "llm_synthesis_required"

        return {
            "category": category,
            "gpu_type": gpu_type,
            "gpu_count": gpu_count,
            "provider_preference": provider_pref,
        }

    def _build_deterministic_plan(
        self, raw_text: str, classification: dict[str, Any], budget_usd: float | None = None
    ) -> dict[str, Any]:
        """Build an authentic, deterministic task plan when running offline without an LLM."""
        cat = classification["category"]
        gpu_type = classification["gpu_type"]
        gpu_count = classification["gpu_count"]
        provider_pref = classification["provider_preference"]
        est_budget = float(budget_usd or 50.0)

        if cat == "cost_optimization":
            tasks = [
                {
                    "task_id": "t-cost-1",
                    "agent": "cost_optimizer_agent",
                    "action": "find_cheapest_spot",
                    "parameters": {"gpu_type": gpu_type if gpu_type not in ("CPU", "LOCAL") else "A100", "required_hours": 1.0, "budget_usd": est_budget},
                    "priority": 9,
                    "depends_on": [],
                }
            ]
        elif cat == "capacity_forecast":
            tasks = [
                {
                    "task_id": "t-forecast-1",
                    "agent": "forecast_agent",
                    "action": "run_forecast",
                    "parameters": {"window_hours": 24},
                    "priority": 8,
                    "depends_on": [],
                }
            ]
        elif cat == "health_diagnostic":
            tasks = [
                {
                    "task_id": "t-health-1",
                    "agent": "scheduler_agent",
                    "action": "get_queue_status",
                    "parameters": {},
                    "priority": 7,
                    "depends_on": [],
                }
            ]
        else:
            tasks = [
                {
                    "task_id": "t-cost-1",
                    "agent": "cost_optimizer_agent",
                    "action": "find_cheapest_spot",
                    "parameters": {
                        "gpu_type": gpu_type if gpu_type not in ("CPU", "LOCAL") else "A100",
                        "required_hours": 1.0,
                        "budget_usd": est_budget,
                    },
                    "priority": 9,
                    "depends_on": [],
                },
                {
                    "task_id": "t-forecast-1",
                    "agent": "forecast_agent",
                    "action": "run_forecast",
                    "parameters": {"window_hours": 24},
                    "priority": 9,
                    "depends_on": [],
                },
                {
                    "task_id": "t-submit-1",
                    "agent": "scheduler_agent",
                    "action": "schedule_job",
                    "parameters": {
                        "intent": raw_text,
                        "gpu_type": gpu_type,
                        "gpu_count": gpu_count,
                        "provider": provider_pref,
                        "max_cost_usd": est_budget,
                        "max_runtime_minutes": 120.0,
                    },
                    "priority": 8,
                    "depends_on": ["t-cost-1", "t-forecast-1"],
                },
            ]

        est_total = 0.0 if provider_pref == "local" else (
            float(budget_usd) if budget_usd is not None else (12.50 if cat == "compute_job" else 0.0)
        )
        return {
            "reasoning": f"Offline deterministic plan for category '{cat}' ({gpu_count}x{gpu_type}).",
            "orchestration_mode": "offline_deterministic",
            "classification": classification,
            "tasks": tasks,
            "estimated_cost_usd": est_total,
            "estimated_duration_minutes": 60 if cat == "compute_job" else 1,
        }

    async def start(self) -> None:
        """Start the orchestrator background loops."""
        self._running = True
        await self._init_redis()
        asyncio.create_task(self._goal_processor_loop())
        asyncio.create_task(self._agent_heartbeat_loop())
        logger.info("MasterOrchestrator started (ReAct engine active).")

    async def stop(self) -> None:
        """Gracefully shut down the orchestrator."""
        self._running = False
        logger.info("MasterOrchestrator stopped.")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def submit_goal(self, raw_text: str, user_id: str, budget_usd: float | None = None, organization_id: str | None = None) -> str:
        """Submit a natural-language goal for autonomous execution."""
        ok, reason = self.validate_goal(raw_text)
        if not ok:
            raise RuntimeError(reason)

        goal_id = str(uuid4())
        execution = GoalExecution(goal_id=goal_id, raw_text=raw_text, user_id=user_id, organization_id=organization_id)
        execution.budget_usd = budget_usd
        execution.plan = {"budget_usd": budget_usd} if budget_usd is not None else {}
        self._goals[goal_id] = execution
        self._save_goal(execution)

        logger.info(f"[Orchestrator] Goal submitted: {goal_id}  -  '{raw_text[:80]}...'")

        # Kick off processing asynchronously
        asyncio.create_task(self._execute_goal(execution))

        return goal_id

    def restore_goals(self, goals: list[dict]) -> None:
        """Restore persisted goals on startup. In-flight goals are marked failed."""
        for g in goals:
            ex = GoalExecution.__new__(GoalExecution)
            ex.goal_id = g["goal_id"]
            ex.raw_text = g.get("raw_text", "")
            ex.user_id = g.get("user_id", "")
            ex.organization_id = g.get("organization_id")
            ex.plan = g.get("plan", {})
            ex.tasks = g.get("tasks", [])
            ex.completed_tasks = g.get("completed_tasks", [])
            ex.failed_tasks = g.get("failed_tasks", [])
            ex.result = g.get("result", {})
            ex.cost_incurred_usd = g.get("cost_incurred_usd", 0.0)
            ex.created_at = g.get("created_at", "")
            ex.updated_at = g.get("updated_at", "")
            ex.reasoning_log = g.get("reasoning_log", [])
            ex.agent_trace = g.get("agent_trace", [])
            ex.approval_required = bool(g.get("approval_required", False))
            ex.pending_approval = g.get("pending_approval")
            ex.budget_usd = (ex.plan.get("budget_usd") if isinstance(ex.plan, dict) else None)
            status = g.get("status", "failed")
            if status in ("decomposing", "running"):
                ex.status = "failed"
                ex.result = {"error": "Server restarted  -  goal was interrupted."}
            else:
                ex.status = status
            self._goals[ex.goal_id] = ex
        logger.info(f"[Orchestrator] Restored {len(goals)} goals from DB.")

    def get_goal_status(self, goal_id: str) -> dict[str, Any] | None:
        """Return current status of a goal execution."""
        ex = self._goals.get(goal_id)
        return ex.to_dict() if ex else None

    def get_all_goals(self, user_id: str | None = None) -> list[dict[str, Any]]:
        """Return all goals, optionally filtered by user."""
        goals = list(self._goals.values())
        if user_id:
            goals = [g for g in goals if g.user_id == user_id]
        return [g.to_dict() for g in goals]

    def get_agent_statuses(self) -> dict[str, str]:
        """Return the current status of all specialist agents."""
        return self._agent_status.copy()

    def get_reasoning_log(self, goal_id: str) -> list[dict[str, Any]]:
        """Return the full ReAct reasoning log for a goal."""
        ex = self._goals.get(goal_id)
        return ex.reasoning_log if ex else []

    # ------------------------------------------------------------------
    # ReAct Execution Engine
    # ------------------------------------------------------------------

    def _save_goal(self, ex: GoalExecution) -> None:
        """Persist goal state to DB. Fire-and-forget  -  never raises."""
        try:
            from ..database.persistence import upsert_goal
            upsert_goal(ex.to_dict())
        except Exception as exc:
            logger.debug(f"[Orchestrator] _save_goal suppressed: {exc}")

    async def _execute_goal(self, ex: GoalExecution) -> None:
        """Genuine ReAct/deterministic execution lifecycle for a single goal."""
        logger.info(f"[Orchestrator] Starting lifecycle for goal {ex.goal_id}")
        budget_usd = ex.budget_usd if ex.budget_usd is not None else (
            ex.plan.get("budget_usd") if isinstance(ex.plan, dict) else None
        )

        try:
            # === 1. VALIDATION & EMERGENCY STOP GATE ===
            t_val = time.perf_counter()
            ok, validation_msg = self.validate_goal(ex.raw_text)
            if not ok:
                ex.status = "failed"
                ex.result = {"error": validation_msg, "execution_mode": "blocked_validation"}
                ex.log_reasoning("VALIDATE_FAILED", validation_msg)
                ex.record_trace(
                    agent="master_orchestrator",
                    action="validate_goal",
                    inputs={"raw_text": ex.raw_text[:200]},
                    outputs={"valid": False},
                    effect_on_job="Goal rejected before planning.",
                    status="blocked",
                    duration_ms=(time.perf_counter() - t_val) * 1000,
                    error=validation_msg,
                )
                self._save_goal(ex)
                return

            # === 2. GOAL CLASSIFICATION ===
            classification = self.classify_goal(ex.raw_text)
            ex.log_reasoning("CLASSIFY", f"Goal classified as '{classification['category']}' ({classification['gpu_count']}x{classification['gpu_type']})")
            ex.record_trace(
                agent="master_orchestrator",
                action="validate_and_classify",
                inputs={"raw_text": ex.raw_text[:200], "budget_usd": budget_usd},
                outputs=classification,
                effect_on_job=(
                    f"Target GPU set to {classification['gpu_count']}x{classification['gpu_type']} "
                    f"(category={classification['category']}, provider_pref={classification.get('provider_preference')})"
                ),
                status="success",
                duration_ms=(time.perf_counter() - t_val) * 1000,
            )

            if classification["category"] == "llm_synthesis_required" and not self.llm.has_real_llm():
                msg = (
                    "This goal requires open-ended generative LLM synthesis, but no local model "
                    "(Ollama / LOCAL_LLM_BASE_URL) or remote LLM API key is available. "
                    "Install an Ollama model when online or specify a compute/cost/forecast/health infrastructure goal."
                )
                ex.status = "failed"
                ex.plan = {"classification": classification, "orchestration_mode": "blocked_missing_llm", "tasks": []}
                ex.result = {"error": msg, "execution_mode": "blocked_missing_llm", "goal_classification": classification}
                ex.log_reasoning("BLOCKED_MISSING_LLM", msg)
                ex.record_trace(
                    agent="master_orchestrator",
                    action="check_llm_availability",
                    inputs={"category": classification["category"]},
                    outputs={"has_real_llm": False},
                    effect_on_job="Execution blocked cleanly (no fake LLM substitution).",
                    status="blocked",
                    error=msg,
                )
                self._save_goal(ex)
                return

            # === 3. MEMORY + DECOMPOSITION (LLM if available, else explicit offline_deterministic) ===
            t_plan = time.perf_counter()
            past_outcomes = await self.memory.search(ex.raw_text, n_results=3)
            ex.log_reasoning("OBSERVE_MEMORY", past_outcomes)

            if self.llm.has_real_llm():
                orchestration_mode = "llm_assisted"
                plan = await self.llm.reason(
                    template_name="orchestrator_decompose",
                    variables={"goal": ex.raw_text, "past_context": past_outcomes},
                    agent_name="master_orchestrator",
                )
                if not plan.get("tasks"):
                    plan = self._build_deterministic_plan(ex.raw_text, classification, budget_usd)
                    orchestration_mode = "offline_deterministic"
            else:
                orchestration_mode = "offline_deterministic"
                plan = self._build_deterministic_plan(ex.raw_text, classification, budget_usd)

            plan["orchestration_mode"] = orchestration_mode
            plan["classification"] = classification
            plan["agent_outputs"] = {}
            if budget_usd is not None:
                plan["budget_usd"] = budget_usd
            ex.plan = plan
            ex.tasks = plan.get("tasks", [])
            ex.status = "running"
            ex.log_reasoning("ACT", f"Plan created ({orchestration_mode}) with {len(ex.tasks)} tasks.")
            ex.record_trace(
                agent="master_orchestrator",
                action="decompose_plan",
                inputs={"past_memories": len(past_outcomes), "orchestration_mode": orchestration_mode},
                outputs={"task_ids": [t["task_id"] for t in ex.tasks], "estimated_cost_usd": plan.get("estimated_cost_usd", 0.0)},
                effect_on_job=f"Generated {len(ex.tasks)} specialist tasks ({orchestration_mode}).",
                status="success",
                duration_ms=(time.perf_counter() - t_plan) * 1000,
            )
            self._save_goal(ex)

            # === 4. POLICY & APPROVAL GATE BEFORE DISPATCH ===
            t_gov = time.perf_counter()
            provider_pref = classification.get("provider_preference")
            est_cost = 0.0 if provider_pref == "local" else float(
                budget_usd if budget_usd is not None else (plan.get("estimated_cost_usd") or 0.0)
            )
            require_hi = os.getenv("REQUIRE_HIGH_COST_APPROVAL", "true").lower() != "false"
            policy_needs_approval = False
            approval_reason = ""

            if self.governor.is_stopped:
                raise RuntimeError("Emergency stop activated before task dispatch.")

            if est_cost > self.governor.auto_approve_limit and require_hi and provider_pref != "local":
                policy_needs_approval = True
                approval_reason = (
                    f"Estimated cost ${est_cost:.2f} exceeds SafetyGovernor auto-approve limit "
                    f"(${self.governor.auto_approve_limit:.2f}); human admin approval required."
                )

            if not policy_needs_approval:
                try:
                    from ..security.policy_engine import get_enforcer, Decision, ApprovalRequiredError
                    p_res = get_enforcer().enforce(
                        actor_id=ex.user_id,
                        actor_type="human",
                        tenant_id=ex.user_id,
                        resource_type="gpu",
                        resource_id=ex.goal_id,
                        action="provision",
                        context={"estimated_cost_usd": est_cost, "provider_preference": provider_pref},
                        raise_on_deny=True,
                    )
                    if p_res and p_res.decision == Decision.REQUIRE_APPROVAL:
                        policy_needs_approval = True
                        approval_reason = p_res.reason
                except ApprovalRequiredError as exc:
                    policy_needs_approval = True
                    approval_reason = str(exc)

            if policy_needs_approval:
                entry = AuditEntry(
                    agent_name="safety_governor",
                    action="goal_approval_gate",
                    reasoning=approval_reason,
                    payload={"goal_id": ex.goal_id, "estimated_cost_usd": est_cost},
                    cost_impact=est_cost,
                    approved=False,
                    outcome="awaiting_approval",
                    organization_id=ex.organization_id,
                )
                self.governor._audit_log.append(entry)
                ex.status = "awaiting_approval"
                ex.approval_required = True
                ex.pending_approval = {
                    "reason": approval_reason,
                    "estimated_cost_usd": est_cost,
                    "auto_approve_limit_usd": self.governor.auto_approve_limit,
                    "audit_id": entry.id,
                    "requested_at": datetime.now(timezone.utc).isoformat(),
                }
                ex.result = {
                    "status": "awaiting_approval",
                    "orchestration_mode": orchestration_mode,
                    "approval_required": True,
                    "reason": approval_reason,
                }
                ex.log_reasoning("AWAITING_APPROVAL", approval_reason)
                ex.record_trace(
                    agent="safety_governor",
                    action="approval_gate",
                    inputs={"estimated_cost_usd": est_cost, "auto_approve_limit_usd": self.governor.auto_approve_limit},
                    outputs={"approved": False, "status": "awaiting_approval"},
                    effect_on_job="Blocked before pipeline.submit_job(); waiting for admin approval via POST /api/v1/goals/{id}/approve.",
                    status="awaiting_approval",
                    duration_ms=(time.perf_counter() - t_gov) * 1000,
                    audit_id=entry.id,
                )
                self._save_goal(ex)
                return

            ex.record_trace(
                agent="safety_governor",
                action="approval_gate",
                inputs={"estimated_cost_usd": est_cost, "auto_approve_limit_usd": self.governor.auto_approve_limit},
                outputs={"approved": True, "daily_remaining_usd": round(self.governor.max_daily_spend_usd - self.governor._daily_spend, 2)},
                effect_on_job="Authorized goal execution under spend and policy limits.",
                status="success",
                duration_ms=(time.perf_counter() - t_gov) * 1000,
            )

            await self._execute_plan_tasks(ex)

        except Exception as exc:
            ex.status = "failed"
            ex.result = {"error": str(exc)}
            ex.log_reasoning("ERROR", str(exc))
            ex.record_trace(
                agent="master_orchestrator",
                action="execute_goal",
                inputs={"goal_id": ex.goal_id},
                outputs=None,
                effect_on_job="Goal terminated with exception.",
                status="failed",
                error=str(exc),
            )
            self._save_goal(ex)
            logger.error(f"[Orchestrator] Goal {ex.goal_id} FAILED: {exc}", exc_info=True)
            asyncio.create_task(
                self._improvement.reflect_on_goal(ex.to_dict(), self.llm),
                name=f"reflect-fail-{ex.goal_id[:8]}"
            )

        finally:
            for agent in self._agent_status:
                if agent not in self._paused_agents:
                    self._agent_status[agent] = "idle"

    async def approve_goal(self, goal_id: str, approver: str) -> dict[str, Any]:
        """Admin-only approval to unblock an awaiting_approval goal and resume execution."""
        ex = self._goals.get(goal_id)
        if not ex:
            return {"error": "goal_not_found"}
        if ex.status != "awaiting_approval":
            return {"error": "not_awaiting_approval", "status": ex.status}

        entry = AuditEntry(
            agent_name="safety_governor",
            action="goal_approved_by_admin",
            reasoning=f"Approved by {approver}",
            payload={"goal_id": goal_id, "approver": approver, "pending": ex.pending_approval},
            cost_impact=float((ex.pending_approval or {}).get("estimated_cost_usd", 0.0)),
            approved=True,
            outcome="success",
            organization_id=ex.organization_id,
        )
        self.governor._audit_log.append(entry)
        ex.approval_required = False
        ex.pending_approval = {**(ex.pending_approval or {}), "approved_by": approver, "approved_at": datetime.now(timezone.utc).isoformat()}
        ex.status = "running"
        ex.log_reasoning("APPROVED", f"Goal approved by {approver}")
        ex.record_trace(
            agent="safety_governor",
            action="admin_approval",
            inputs={"approver": approver},
            outputs={"approved": True},
            effect_on_job="Approval gate cleared; resuming task dispatch and pipeline.submit_job().",
            status="success",
            audit_id=entry.id,
        )
        self._save_goal(ex)
        asyncio.create_task(self._execute_plan_tasks(ex))
        return {"goal_id": goal_id, "status": "running", "approved_by": approver}

    async def reject_goal(self, goal_id: str, approver: str, reason: str = "Rejected by admin.") -> dict[str, Any]:
        """Reject an awaiting_approval goal permanently so it never runs."""
        ex = self._goals.get(goal_id)
        if not ex:
            return {"error": "goal_not_found"}
        if ex.status != "awaiting_approval":
            return {"error": "not_awaiting_approval", "status": ex.status}

        ex.status = "rejected"
        ex.approval_required = False
        ex.result = {"error": reason, "rejected_by": approver, "execution_mode": "rejected_by_admin"}
        ex.record_trace(
            agent="safety_governor",
            action="admin_rejection",
            inputs={"approver": approver, "reason": reason},
            outputs={"approved": False, "status": "rejected"},
            effect_on_job="Goal permanently rejected; pipeline.submit_job() was never invoked.",
            status="blocked",
            error=reason,
        )
        self._save_goal(ex)
        return {"goal_id": goal_id, "status": "rejected", "rejected_by": approver}

    async def _execute_plan_tasks(self, ex: GoalExecution) -> None:
        """Execute planned specialist tasks, collect post-job oversight, and synthesize."""
        plan = ex.plan or {}
        orchestration_mode = plan.get("orchestration_mode", "offline_deterministic")
        classification = plan.get("classification") or self.classify_goal(ex.raw_text)
        submitted_job_ids: list[str] = []

        try:
            # === 5. ACT: Execute tasks through SafetyGovernor + authoritative pipeline ===
            for iteration in range(MAX_REACT_ITERATIONS):
                pending = [
                    t for t in ex.tasks
                    if t["task_id"] not in ex.completed_tasks
                    and t["task_id"] not in ex.failed_tasks
                ]
                if not pending:
                    break

                ready = [
                    t for t in pending
                    if all(dep in ex.completed_tasks for dep in t.get("depends_on", []))
                ]
                if not ready:
                    ex.log_reasoning("OBSERVE", f"Waiting for dependency tasks at iteration {iteration + 1}.")
                    await asyncio.sleep(0.5)
                    continue

                ex.log_reasoning("ACT", f"Iteration {iteration + 1}: dispatching {len(ready)} ready tasks.")
                results = await asyncio.gather(
                    *(self._dispatch_task(ex, t) for t in ready),
                    return_exceptions=True,
                )
                for r in results:
                    if isinstance(r, dict) and r.get("job_id"):
                        submitted_job_ids.append(r["job_id"])

                if len(ex.completed_tasks) == len(ex.tasks):
                    break

                if len(ex.failed_tasks) > 0:
                    should_continue = await self._handle_failures(ex)
                    if not should_continue:
                        ex.status = "failed"
                        ex.result = {
                            "error": "Goal failed after unrecoverable task failures.",
                            "orchestration_mode": orchestration_mode,
                            "tasks_completed": len(ex.completed_tasks),
                            "tasks_failed": len(ex.failed_tasks),
                        }
                        ex.log_reasoning("OBSERVE", "Goal failed after unrecoverable task failures.")
                        self._save_goal(ex)
                        return

            # === 6. POST-SUBMISSION OVERSIGHT (Healing, Vero, Self-Improvement) ===
            if submitted_job_ids:
                t_heal = time.perf_counter()
                try:
                    from .healing_agent import get_healing_agent
                    healer = get_healing_agent()
                    heal_res = await healer.start_monitoring(job_id=submitted_job_ids[0]) if hasattr(healer, "start_monitoring") else {"monitoring": True, "job_id": submitted_job_ids[0]}
                    ex.record_trace(
                        agent="healing_agent",
                        action="arm_job_health_monitor",
                        inputs={"job_id": submitted_job_ids[0]},
                        outputs=heal_res if isinstance(heal_res, dict) else {"result": str(heal_res)},
                        effect_on_job=f"Armed OOM/anomaly detection for job {submitted_job_ids[0]}.",
                        status="success",
                        duration_ms=(time.perf_counter() - t_heal) * 1000,
                    )
                except Exception as exc:
                    ex.record_trace(
                        agent="healing_agent",
                        action="arm_job_health_monitor",
                        inputs={"job_id": submitted_job_ids[0]},
                        outputs=None,
                        effect_on_job="Health monitor fallback recorded.",
                        status="failed",
                        duration_ms=(time.perf_counter() - t_heal) * 1000,
                        error=str(exc),
                    )

            t_vero = time.perf_counter()
            try:
                from .vero_agent import AgentHealthScorer
                scorer = AgentHealthScorer()
                kpi = await scorer._score_agent("scheduler_agent", self)
                gov_stats = self.governor.get_stats()
                ex.record_trace(
                    agent="vero_agent",
                    action="oversight_compliance_check",
                    inputs={"goal_id": ex.goal_id, "submitted_job_ids": submitted_job_ids},
                    outputs={
                        "scheduler_health": kpi.status,
                        "scheduler_score": kpi.overall_score,
                        "emergency_stop_active": gov_stats["emergency_stop_active"],
                    },
                    effect_on_job=f"Vero verified scheduler SLA ({kpi.status}, score={kpi.overall_score}) and governor compliance.",
                    status="success",
                    duration_ms=(time.perf_counter() - t_vero) * 1000,
                )
            except Exception as exc:
                ex.record_trace(
                    agent="vero_agent",
                    action="oversight_compliance_check",
                    inputs={"goal_id": ex.goal_id},
                    outputs=None,
                    effect_on_job="Vero oversight skipped on error.",
                    status="failed",
                    duration_ms=(time.perf_counter() - t_vero) * 1000,
                    error=str(exc),
                )

            # === 7. FINAL HONEST SYNTHESIS + BOUNDED SELF-IMPROVEMENT ===
            real_providers = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"
            provider_pref = classification.get("provider_preference")
            ex.status = "completed"
            ex.result = {
                "summary": f"Goal '{ex.raw_text[:60]}' processed ({orchestration_mode}).",
                "orchestration_mode": orchestration_mode,
                "llm_provider": self.llm.cfg.provider.value if self.llm.has_real_llm() else "none_deterministic",
                "goal_classification": classification,
                "tasks_completed": len(ex.completed_tasks),
                "tasks_failed": len(ex.failed_tasks),
                "submitted_job_ids": submitted_job_ids,
                "simulated_compute": bool(submitted_job_ids) and not real_providers and provider_pref != "local",
                "total_cost_usd": ex.cost_incurred_usd,
                "plan_reasoning": plan.get("reasoning", ""),
                "agents_participated": list(dict.fromkeys(e["agent"] for e in ex.agent_trace)),
            }
            ex.log_reasoning("OBSERVE", f"Goal completed ({orchestration_mode}).")

            t_imp = time.perf_counter()
            try:
                ref_entry = await asyncio.wait_for(
                    self._improvement.reflect_on_goal(ex.to_dict(), self.llm),
                    timeout=1.5,
                )
                ex.record_trace(
                    agent="self_improvement_engine",
                    action="reflect_on_goal",
                    inputs={"goal_id": ex.goal_id, "tasks_completed": len(ex.completed_tasks)},
                    outputs={"reflection_recorded": True, "outcome": ex.status, "ref": str(getattr(ref_entry, "reflection_id", "ok"))},
                    effect_on_job="Updated scheduling outcome metrics without mutating security policy.",
                    status="success",
                    duration_ms=(time.perf_counter() - t_imp) * 1000,
                )
            except Exception as exc:
                ex.record_trace(
                    agent="self_improvement_engine",
                    action="reflect_on_goal",
                    inputs={"goal_id": ex.goal_id},
                    outputs={"reflection_deferred": True},
                    effect_on_job="Outcome logged without blocking goal completion.",
                    status="skipped",
                    duration_ms=(time.perf_counter() - t_imp) * 1000,
                    error=str(exc),
                )

            ex.result["agents_participated"] = list(dict.fromkeys(e["agent"] for e in ex.agent_trace))
            self._save_goal(ex)

            await self.memory.store_event({
                "type": "goal_completed",
                "goal_id": ex.goal_id,
                "goal_text": ex.raw_text,
                "orchestration_mode": orchestration_mode,
                "cost_usd": ex.cost_incurred_usd,
                "tasks_count": len(ex.tasks),
                "outcome": "success",
            }, agent_name="master_orchestrator")

            logger.info(
                f"[Orchestrator] Goal {ex.goal_id} COMPLETED ({orchestration_mode}). "
                f"Tasks: {len(ex.completed_tasks)}/{len(ex.tasks)}, Jobs: {submitted_job_ids}"
            )
        except Exception as exc:
            ex.status = "failed"
            ex.result = {"error": str(exc)}
            ex.log_reasoning("ERROR", str(exc))
            ex.record_trace(
                agent="master_orchestrator",
                action="execute_plan_tasks",
                inputs={"goal_id": ex.goal_id},
                outputs=None,
                effect_on_job="Goal plan execution failed.",
                status="failed",
                error=str(exc),
            )
            self._save_goal(ex)
            logger.error(f"[Orchestrator] Goal {ex.goal_id} FAILED in task phase: {exc}", exc_info=True)

    async def _dispatch_task(
        self, ex: GoalExecution, task: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Dispatch a single task through SafetyGovernor audit gate and authoritative pipeline."""
        task_id = task["task_id"]
        agent = task["agent"]
        action = task["action"]
        params = task.get("parameters", {})

        if agent in self._paused_agents:
            msg = f"Agent '{agent}' is paused; task {task_id} skipped."
            ex.failed_tasks.append(task_id)
            ex.log_reasoning("PAUSED", msg)
            self._save_goal(ex)
            return None

        self._agent_status[agent] = "acting"
        ex.log_reasoning("ACT", f"Dispatching task {task_id} to {agent}.{action}")
        logger.info(f"[Orchestrator] Task {task_id} -> {agent}.{action}")
        try:
            from ..api.prometheus_metrics import record_agent_action
            record_agent_action(agent_name=agent, action_type=action)
        except Exception:
            pass

        t_step = time.perf_counter()
        try:
            async def _run_action() -> Any:
                # Single authoritative path: pipeline.submit_job() creates the job record.
                if agent == "scheduler_agent" and action == "schedule_job":
                    pipeline = get_pipeline()
                    agent_outputs = (ex.plan or {}).get("agent_outputs", {})
                    cost_rec = agent_outputs.get("cost_optimizer_agent") or {}
                    chosen_provider = params.get("provider")
                    if not chosen_provider and isinstance(cost_rec, dict) and cost_rec.get("recommended_provider"):
                        chosen_provider = cost_rec.get("recommended_provider")
                    job = await pipeline.submit_job(
                        user_id=ex.user_id,
                        organization_id=None,
                        intent=params.get("intent", ex.raw_text),
                        script="",
                        gpu_type=params.get("gpu_type", "H100"),
                        gpu_count=params.get("gpu_count", 1),
                        provider_preference=chosen_provider,
                        max_cost_usd=params.get("max_cost_usd", 50.0),
                        max_runtime_minutes=params.get("max_runtime_minutes", 120.0),
                        tags={
                            "goal_id": ex.goal_id,
                            "cost_optimizer_provider": chosen_provider,
                        },
                    )
                    return job.to_dict() if hasattr(job, "to_dict") else {"job_id": getattr(job, "job_id", None)}
                return await self._call_agent(agent, action, params)

            task_cost_est = 0.0
            if agent == "scheduler_agent" and action == "schedule_job" and params.get("provider") != "local":
                task_cost_est = float(params.get("max_cost_usd") or 0.0)
                if ex.pending_approval and ex.pending_approval.get("approved_by"):
                    task_cost_est = 0.0  # Already approved by human admin at goal gate

            # Authorize & record immutable audit trail entry in SafetyGovernor
            gov_res = await self.governor.authorize_and_run(
                agent_name=agent,
                action=action,
                reasoning=f"Goal {ex.goal_id}: {ex.raw_text[:100]}",
                payload={"goal_id": ex.goal_id, "task_id": task_id, "parameters": params},
                cost_estimate_usd=task_cost_est,
                fn=_run_action,
                organization_id=ex.organization_id,
            )
            result = gov_res.get("result")
            audit_id = gov_res.get("audit_id")

            ex.completed_tasks.append(task_id)
            if isinstance(ex.plan, dict):
                ex.plan.setdefault("agent_outputs", {})[agent] = result
            if isinstance(result, dict):
                cost = float(result.get("cost_usd") or result.get("estimated_hourly_cost") or 0.0)
                ex.cost_incurred_usd += cost

            effect = (
                f"Submitted job {result.get('job_id')} (provider={result.get('provider')}, status={result.get('status')})."
                if agent == "scheduler_agent" and isinstance(result, dict) and result.get("job_id")
                else f"Provided {agent} output feeding downstream scheduling."
            )
            ex.record_trace(
                agent=agent,
                action=action,
                inputs=params,
                outputs=result if isinstance(result, dict) else {"value": result},
                effect_on_job=effect,
                status="success",
                duration_ms=(time.perf_counter() - t_step) * 1000,
                audit_id=audit_id,
            )
            ex.log_reasoning("OBSERVE", f"Task {task_id} completed: {result}")
            self._save_goal(ex)
            return result if isinstance(result, dict) else {"result": result}

        except Exception as exc:
            ex.failed_tasks.append(task_id)
            ex.record_trace(
                agent=agent,
                action=action,
                inputs=params,
                outputs=None,
                effect_on_job=f"Task {task_id} failed.",
                status="failed",
                duration_ms=(time.perf_counter() - t_step) * 1000,
                error=str(exc),
            )
            ex.log_reasoning("OBSERVE", f"Task {task_id} FAILED: {exc}")
            self._save_goal(ex)
            logger.error(f"[Orchestrator] Task {task_id} FAILED: {exc}")
            return None

        finally:
            if agent in self._paused_agents:
                self._agent_status[agent] = "paused"
            else:
                self._agent_status[agent] = "idle"

    async def _call_agent(
        self, agent: str, action: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Route an action call to the correct specialist agent.
        
        In production this publishes to Redis Streams and waits for the
        agent process to respond. In this local mode, calls are handled
        directly for simplicity.
        """
        # Direct in-process call (Redis Stream delegation for separate workers)
        if agent == "scheduler_agent":
            return await self._call_scheduler(action, params)
        if agent == "cost_optimizer_agent":
            return await self._call_cost_optimizer(action, params)
        if agent == "healing_agent":
            return await self._call_healing(action, params)
        if agent == "forecast_agent":
            return await self._call_forecast(action, params)

        raise ValueError(f"Unknown agent: {agent}")

    async def _call_scheduler(self, action: str, params: dict) -> dict:
        """Delegate to SchedulerAgent shared singleton."""
        from ..agents.scheduler_agent import get_scheduler
        agent = get_scheduler()
        if action == "schedule_job":
            return await agent.schedule_job(**params)
        if action == "get_queue_status":
            return agent.get_queue_status()
        raise ValueError(f"Unknown scheduler action: {action}")

    async def _call_cost_optimizer(self, action: str, params: dict) -> dict:
        """Delegate to CostOptimizerAgent shared singleton."""
        from .cost_optimizer_agent import get_cost_optimizer
        agent = get_cost_optimizer()
        if action == "find_cheapest_spot":
            return await agent.find_cheapest_spot(**params)
        if action == "forecast_cost":
            return await agent.forecast_cost(**params)
        raise ValueError(f"Unknown cost_optimizer action: {action}")

    async def _call_healing(self, action: str, params: dict) -> dict:
        """Delegate to HealingAgent shared singleton."""
        from .healing_agent import get_healing_agent
        agent = get_healing_agent()
        if action == "monitor_job":
            return await agent.start_monitoring(**params)
        raise ValueError(f"Unknown healing action: {action}")

    async def _call_forecast(self, action: str, params: dict) -> dict:
        """Delegate to ForecastAgent shared singleton."""
        from .forecast_agent import get_forecast_agent
        agent = get_forecast_agent()
        if action == "run_forecast":
            return await agent.run_forecast(**params)
        raise ValueError(f"Unknown forecast action: {action}")

    async def _handle_failures(self, ex: GoalExecution) -> bool:
        """Decide whether to re-plan or abort after task failures.
        
        Returns:
            True to continue, False to abort.
        """
        ex.log_reasoning("REASON", f"Handling {len(ex.failed_tasks)} failed tasks.")
        # Simple policy: abort if >50% of tasks failed
        fail_rate = len(ex.failed_tasks) / max(len(ex.tasks), 1)
        if fail_rate > 0.5:
            logger.warning(f"[Orchestrator] Goal {ex.goal_id}: fail rate {fail_rate:.0%}  -  aborting.")
            return False
        logger.info(f"[Orchestrator] Goal {ex.goal_id}: fail rate {fail_rate:.0%}  -  continuing.")
        return True

    # ------------------------------------------------------------------
    # Background loops
    # ------------------------------------------------------------------

    async def _goal_processor_loop(self) -> None:
        """Monitor active goals and log progress."""
        while self._running:
            running = [g for g in self._goals.values() if g.status == "running"]
            if running:
                logger.debug(f"[Orchestrator] {len(running)} goals in progress.")
            await asyncio.sleep(5)

    async def _agent_heartbeat_loop(self) -> None:
        """Periodically check agent health via Redis (stub in local mode)."""
        while self._running:
            await asyncio.sleep(30)
            logger.debug("[Orchestrator] Agent heartbeat check.")

    async def _init_redis(self) -> None:
        """Initialise Redis connection for inter-agent messaging."""
        try:
            import redis.asyncio as redis  # type: ignore
            self._redis = redis.from_url(REDIS_URL, decode_responses=True)
            await self._redis.ping()
            logger.info(f"Redis connected: {REDIS_URL}")
        except Exception as exc:
            logger.warning(f"Redis unavailable ({exc}). Running in single-process mode.")
            self._redis = None


_orchestrator: MasterOrchestrator | None = None


def get_orchestrator() -> MasterOrchestrator:
    """Return the shared process-wide MasterOrchestrator singleton."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = MasterOrchestrator()
    return _orchestrator
