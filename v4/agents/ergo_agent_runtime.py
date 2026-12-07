# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Controlled Amazon Ergo Agent Runtime
==============================================
Bounded, policy-governed, multi-step tool-use runtime connecting Amazon Ergo 1.0
(via the unified inference gateway) to OrQuanta's specialist agent capabilities.

Security & reliability invariants:
- Explicit per-agent tool allowlists and JSON argument validation.
- Fail-closed tenant isolation (user_id + organization_id checked on every read/action).
- Bounded steps, tool calls, execution duration, cost budget, and loop detection.
- Prompt-injection triage + secret redaction on all untrusted tool outputs.
- Human approval gates via GovernanceEngine + SafetyGovernor (no system self-approval).
- Honest separation between Amazon Ergo LLM-driven execution and explicit
  offline deterministic diagnostics when real inference is disabled/unconfigured.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from ..security.agent_runtime import (
    InjectionRisk,
    InputSource,
    get_agent_runtime,
)
from ..security.governance_approvals import ApprovalStatus, get_governance_engine
from ..security.policy_engine import Decision, PolicyDeniedError, get_enforcer
from .safety_governor import AuditEntry, get_governor

logger = logging.getLogger("orquanta.agents.ergo_runtime")

_AWS_KEY_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)(aws_secret_access_key|secret_key|password|api_key|token)\s*[:=]\s*['\"]?([^\s'\"]{8,})"
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact_sensitive_text(text: str) -> str:
    """Apply OrQuanta runtime redaction plus AWS key/secret masking."""
    runtime = get_agent_runtime()
    res = runtime.validate_output(text or "")
    cleaned = res.redacted_content
    cleaned = _AWS_KEY_RE.sub("[AWS_ACCESS_KEY_REDACTED]", cleaned)
    cleaned = _SECRET_ASSIGN_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", cleaned)
    return cleaned


@dataclass
class ExecutionContext:
    """Immutable tenant/correlation context threaded through every tool call."""

    execution_id: str
    trace_id: str
    agent_id: str
    user_id: str
    organization_id: str
    user_role: str = "developer"
    model_id: str = "amazon-ergo-1.0"
    workspace_root: str = ""


ToolHandler = Callable[[Dict[str, Any], ExecutionContext], Awaitable[Dict[str, Any]]]


@dataclass
class ErgoToolDefinition:
    """Explicit tool declaration exposed to Amazon Ergo with schema & risk metadata."""

    name: str
    description: str
    parameters: Dict[str, Any]
    handler: ToolHandler
    risk_level: str = "low"  # low | medium | high
    requires_approval: bool = False
    required_scope: str = "api:internal"

    def to_openai_tool(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ErgoAgentProfile:
    """Configuration & strict capability boundary for an Ergo-powered agent."""

    agent_id: str
    display_name: str
    role: str
    description: str
    system_prompt: str
    permitted_tools: Set[str]
    max_steps: int = 8
    max_tool_calls: int = 12
    max_duration_seconds: int = 120
    max_cost_usd: float = 5.0


@dataclass
class ErgoExecutionRecord:
    """Full inspectable state, timeline, tool logs, and outputs of an agent run."""

    execution_id: str
    trace_id: str
    agent_id: str
    agent_name: str
    goal: str
    model_id: str
    user_id: str
    organization_id: str
    status: str = "running"  # running | awaiting_approval | completed | failed | cancelled | blocked
    execution_mode: str = "ergo_agentic"  # ergo_agentic | offline_deterministic
    llm_used: bool = False
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    steps: List[Dict[str, Any]] = field(default_factory=list)
    tool_logs: List[Dict[str, Any]] = field(default_factory=list)
    proposed_actions: List[Dict[str, Any]] = field(default_factory=list)
    pending_approval: Optional[Dict[str, Any]] = None
    final_report: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    cancelled: bool = False
    usage: Dict[str, Any] = field(
        default_factory=lambda: {
            "model_calls": 0,
            "tool_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "cached_input_tokens": 0,
            "cost_usd": 0.0,
            "usage_source": "none",
        }
    )
    # Internal state for resuming after human approval
    _messages: List[Dict[str, Any]] = field(default_factory=list, repr=False)
    _pending_tool_call: Optional[Dict[str, Any]] = field(default=None, repr=False)
    _step_counter: int = field(default=0, repr=False)
    _runtime_session_id: str = field(default="", repr=False)
    _call_history_hashes: List[str] = field(default_factory=list, repr=False)
    _inference_fn: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = field(default=None, repr=False)
    _user_role: str = field(default="developer", repr=False)

    def add_step(
        self,
        phase: str,
        summary: str,
        *,
        status: str = "success",
        tool_name: Optional[str] = None,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.steps.append({
            "step_index": len(self.steps) + 1,
            "phase": phase,
            "summary": redact_sensitive_text(summary),
            "status": status,
            "tool_name": tool_name,
            "latency_ms": round(latency_ms, 2),
            "cost_usd": round(cost_usd, 6),
            "details": details or {},
            "timestamp": _now_iso(),
        })
        self.updated_at = _now_iso()

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        for k in list(d.keys()):
            if k.startswith("_"):
                d.pop(k, None)
        return d


def _validate_tool_arguments(schema: Dict[str, Any], args: Any) -> Dict[str, Any]:
    """Validate tool arguments strictly against a JSON Schema object definition."""
    if not isinstance(args, dict):
        raise ValueError("Tool arguments must be a JSON object.")
    props = schema.get("properties") or {}
    required = schema.get("required") or []
    for req in required:
        if req not in args or args[req] is None or args[req] == "":
            raise ValueError(f"Missing required parameter '{req}'.")

    validated: Dict[str, Any] = {}
    type_map = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "object": dict,
        "array": list,
    }
    for key, val in args.items():
        if key not in props:
            # Drop unexpected keys to prevent schema pollution
            continue
        expected_type = props[key].get("type")
        if expected_type == "integer" and isinstance(val, bool):
            raise ValueError(f"Parameter '{key}' must be integer, not boolean.")
        if expected_type and expected_type in type_map and not isinstance(val, type_map[expected_type]):
            raise ValueError(f"Parameter '{key}' expected type {expected_type}.")
        if isinstance(val, str) and len(val) > 32000:
            raise ValueError(f"Parameter '{key}' exceeds max length (32000).")
        if "enum" in props[key] and val not in props[key]["enum"]:
            raise ValueError(f"Parameter '{key}' must be one of {props[key]['enum']}.")
        validated[key] = val
    return validated


class ErgoAgentRuntime:
    """Coordinator managing profiles, registered tools, executions, and approvals."""

    def __init__(self) -> None:
        self._tools: Dict[str, ErgoToolDefinition] = {}
        self._profiles: Dict[str, ErgoAgentProfile] = {}
        self._executions: Dict[str, ErgoExecutionRecord] = {}
        self._offline_planners: Dict[str, Callable[[ErgoExecutionRecord, ExecutionContext], Awaitable[Dict[str, Any]]]] = {}

    def register_tool(self, tool: ErgoToolDefinition) -> None:
        self._tools[tool.name] = tool

    def register_profile(
        self,
        profile: ErgoAgentProfile,
        offline_planner: Optional[Callable[[ErgoExecutionRecord, ExecutionContext], Awaitable[Dict[str, Any]]]] = None,
    ) -> None:
        self._profiles[profile.agent_id] = profile
        if offline_planner is not None:
            self._offline_planners[profile.agent_id] = offline_planner

    def list_profiles(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for p in self._profiles.values():
            tools_meta = []
            for tname in sorted(p.permitted_tools):
                td = self._tools.get(tname)
                if td:
                    tools_meta.append({
                        "name": td.name,
                        "description": td.description,
                        "risk_level": td.risk_level,
                        "requires_approval": td.requires_approval,
                    })
            out.append({
                "agent_id": p.agent_id,
                "display_name": p.display_name,
                "role": p.role,
                "description": p.description,
                "max_steps": p.max_steps,
                "max_tool_calls": p.max_tool_calls,
                "max_duration_seconds": p.max_duration_seconds,
                "max_cost_usd": p.max_cost_usd,
                "tools": tools_meta,
            })
        return out

    def get_profile(self, agent_id: str) -> Optional[ErgoAgentProfile]:
        return self._profiles.get(agent_id)

    def _audit(
        self,
        agent_id: str,
        action: str,
        reasoning: str,
        payload: Dict[str, Any],
        outcome: str,
        approved: bool = True,
        cost_impact: float = 0.0,
    ) -> None:
        try:
            gov = get_governor()
            entry = AuditEntry(
                agent_name=f"ergo.{agent_id}",
                action=action,
                reasoning=redact_sensitive_text(reasoning)[:500],
                payload=json.loads(redact_sensitive_text(json.dumps(payload, default=str))),
                outcome=outcome,
                cost_impact=cost_impact,
                approved=approved,
            )
            gov._audit_log.append(entry)
        except Exception as exc:
            logger.debug("[ergo_runtime] audit append skipped: %s", exc)

    def get_execution(
        self,
        execution_id: str,
        *,
        user_id: str,
        organization_id: str,
        role: str = "developer",
    ) -> Optional[ErgoExecutionRecord]:
        rec = self._executions.get(execution_id)
        if not rec:
            return None
        if role not in ("admin", "superadmin"):
            if rec.organization_id != organization_id or rec.user_id != user_id:
                return None
        return rec

    def list_executions(
        self,
        *,
        user_id: str,
        organization_id: str,
        role: str = "developer",
        agent_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        rows = list(self._executions.values())
        if role not in ("admin", "superadmin"):
            rows = [r for r in rows if r.organization_id == organization_id and r.user_id == user_id]
        else:
            rows = [r for r in rows if r.organization_id == organization_id or not organization_id]
        if agent_id:
            rows = [r for r in rows if r.agent_id == agent_id]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return [r.to_dict() for r in rows[:limit]]

    async def start_execution(
        self,
        *,
        agent_id: str,
        goal: str,
        user_id: str,
        organization_id: str,
        user_role: str = "developer",
        model_id: str = "amazon-ergo-1.0",
        max_steps: Optional[int] = None,
        max_cost_usd: Optional[float] = None,
        workspace_root: str = "",
        allow_offline_fallback: bool = True,
        inference_fn: Optional[Callable[..., Awaitable[Dict[str, Any]]]] = None,
    ) -> ErgoExecutionRecord:
        """Start and run (until completion or approval pause) a bounded Ergo agent execution."""
        profile = self._profiles.get(agent_id)
        if profile is None:
            raise ValueError(f"Unknown Amazon Ergo agent '{agent_id}'.")

        governor = get_governor()
        if governor.is_stopped:
            raise PermissionError(f"Emergency stop active: {governor._stop_reason}")

        cleaned_goal = (goal or "").strip()
        if len(cleaned_goal) < 4:
            raise ValueError("Objective must be at least 4 characters.")

        # Policy gate at agent boundary
        try:
            get_enforcer().enforce(
                actor_id=user_id,
                actor_type="human",
                tenant_id=organization_id,
                resource_type="agent",
                resource_id=agent_id,
                action="execute",
                context={"model_id": model_id, "role": user_role},
                raise_on_deny=True,
            )
        except PolicyDeniedError as exc:
            raise PermissionError(str(exc)) from exc

        exec_id = f"ergo-exec-{uuid.uuid4().hex[:12]}"
        trace_id = f"trc-{uuid.uuid4().hex[:16]}"
        effective_max_steps = max(1, min(int(max_steps or profile.max_steps), 16))
        effective_max_cost = float(max_cost_usd if max_cost_usd is not None else profile.max_cost_usd)

        # Prompt-injection scan on incoming objective
        sec = get_agent_runtime()
        goal_scan = sec.assess_injection_risk(cleaned_goal, InputSource.USER_DIRECT)

        session = sec.create_session(
            agent_id=f"ergo.{agent_id}",
            tenant_id=organization_id,
            permitted_tools=set(profile.permitted_tools),
            permitted_permissions={self._tools[t].required_scope for t in profile.permitted_tools if t in self._tools},
            max_execution_seconds=profile.max_duration_seconds,
            max_spend_usd=effective_max_cost,
            max_tool_calls=profile.max_tool_calls,
        )

        rec = ErgoExecutionRecord(
            execution_id=exec_id,
            trace_id=trace_id,
            agent_id=agent_id,
            agent_name=profile.display_name,
            goal=redact_sensitive_text(cleaned_goal),
            model_id=model_id,
            user_id=user_id,
            organization_id=organization_id,
            _runtime_session_id=session.session_id,
            _inference_fn=inference_fn,
            _user_role=user_role,
        )
        self._executions[exec_id] = rec

        rec.add_step(
            "plan",
            f"Initialized {profile.display_name} session (max_steps={effective_max_steps}, max_cost=${effective_max_cost:.2f}, trace={trace_id}).",
            details={
                "injection_risk": goal_scan.risk.value,
                "permitted_tools": sorted(profile.permitted_tools),
            },
        )
        self._audit(
            agent_id,
            "ergo_execution_start",
            f"Started {agent_id} for org={organization_id[:8]} trace={trace_id}",
            {"execution_id": exec_id, "model_id": model_id, "injection_risk": goal_scan.risk.value},
            "started",
        )

        if goal_scan.risk == InjectionRisk.HIGH:
            rec.status = "blocked"
            rec.error = f"Objective blocked by prompt-injection defence signals: {goal_scan.signals}"
            rec.add_step("policy", rec.error, status="blocked", details=goal_scan.to_dict())
            self._audit(agent_id, "injection_blocked", rec.error, {"execution_id": exec_id}, "blocked", approved=False)
            sec.terminate_session(session.session_id, "prompt_injection_blocked")
            return rec

        ctx = ExecutionContext(
            execution_id=exec_id,
            trace_id=trace_id,
            agent_id=agent_id,
            user_id=user_id,
            organization_id=organization_id,
            user_role=user_role,
            model_id=model_id,
            workspace_root=workspace_root,
        )

        from ..inference.gateway import _is_real_inference_enabled
        use_llm = inference_fn is not None or (
            _is_real_inference_enabled() and self._has_ergo_credentials(model_id, user_id, organization_id)
        )

        if not use_llm:
            if not allow_offline_fallback:
                rec.status = "blocked"
                rec.error = (
                    "Amazon Ergo real inference is disabled or unconfigured "
                    "(USE_REAL_INFERENCE=true and Bedrock/self-hosted credentials required)."
                )
                rec.add_step("policy", rec.error, status="blocked")
                sec.terminate_session(session.session_id, "missing_inference_credentials")
                return rec
            await self._run_offline_deterministic(rec, profile, ctx)
            sec.terminate_session(session.session_id, "completed_offline")
            return rec

        rec._messages = [
            {"role": "system", "content": profile.system_prompt},
            {"role": "user", "content": cleaned_goal},
        ]
        await self._drive_loop(rec, profile, ctx, max_steps=effective_max_steps, max_cost_usd=effective_max_cost)
        return rec

    def _has_ergo_credentials(self, model_id: str, user_id: str, organization_id: str) -> bool:
        from ..inference.gateway import _resolve_route, _adapter_for_route, _resolve_credentials
        route = _resolve_route(model_id)
        if not route:
            return False
        adapter = _adapter_for_route(route)
        if adapter is None:
            return False
        try:
            creds = _resolve_credentials(route["provider"], {"user_id": user_id, "org_id": organization_id}, adapter)
            return bool(creds and adapter.validate_credentials(creds))
        except Exception:
            return False

    async def _run_offline_deterministic(
        self,
        rec: ErgoExecutionRecord,
        profile: ErgoAgentProfile,
        ctx: ExecutionContext,
    ) -> None:
        """Run honest read-only deterministic diagnostics when Ergo inference is inactive."""
        rec.execution_mode = "offline_deterministic"
        rec.llm_used = False
        planner = self._offline_planners.get(profile.agent_id)
        t0 = time.monotonic()
        if planner is None:
            rec.status = "completed"
            rec.final_report = {
                "summary": f"{profile.display_name} offline inspection completed without invoking Amazon Ergo LLM.",
                "execution_mode": "offline_deterministic",
                "note": "Configure USE_REAL_INFERENCE=true and Amazon Bedrock or self-hosted Ergo endpoint for generative multi-step reasoning.",
            }
            rec.add_step("complete", rec.final_report["summary"], latency_ms=(time.monotonic() - t0) * 1000)
            return

        try:
            report = await planner(rec, ctx)
            rec.status = "completed"
            rec.final_report = report
            rec.add_step(
                "complete",
                str(report.get("summary") or f"{profile.display_name} deterministic analysis finished."),
                latency_ms=(time.monotonic() - t0) * 1000,
                details={"execution_mode": "offline_deterministic"},
            )
            self._audit(
                profile.agent_id,
                "ergo_offline_deterministic",
                rec.final_report.get("summary", ""),
                {"execution_id": rec.execution_id},
                "completed",
            )
        except Exception as exc:
            rec.status = "failed"
            rec.error = redact_sensitive_text(str(exc))
            rec.add_step("recovery", f"Deterministic analysis failed: {rec.error}", status="failed")

    async def _call_gateway_model(
        self,
        rec: ErgoExecutionRecord,
        tools_payload: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if rec._inference_fn is not None:
            return await rec._inference_fn(
                model_id=rec.model_id,
                messages=rec._messages,
                tools=tools_payload,
                tenant={"user_id": rec.user_id, "org_id": rec.organization_id, "models": ["*"]},
            )
        from ..inference.gateway import route_inference_request
        return await route_inference_request(
            model_id=rec.model_id,
            messages=rec._messages,
            stream=False,
            max_tokens=4096,
            temperature=0.2,
            tenant={"user_id": rec.user_id, "org_id": rec.organization_id, "models": ["*"]},
            tools=tools_payload,
            tool_choice="auto",
        )

    async def _drive_loop(
        self,
        rec: ErgoExecutionRecord,
        profile: ErgoAgentProfile,
        ctx: ExecutionContext,
        *,
        max_steps: int,
        max_cost_usd: float,
    ) -> None:
        sec = get_agent_runtime()
        gov = get_governor()
        t_start = time.monotonic()
        tools_payload = [
            self._tools[t].to_openai_tool()
            for t in sorted(profile.permitted_tools)
            if t in self._tools
        ]

        while rec._step_counter < max_steps:
            if rec.cancelled:
                rec.status = "cancelled"
                rec.error = "Execution cancelled by user."
                rec.add_step("complete", "Execution cancelled by operator.", status="cancelled")
                sec.terminate_session(rec._runtime_session_id, "cancelled")
                return

            if gov.is_stopped:
                rec.status = "blocked"
                rec.error = f"Emergency stop active: {gov._stop_reason}"
                rec.add_step("policy", rec.error, status="blocked")
                sec.terminate_session(rec._runtime_session_id, "emergency_stop")
                return

            if (time.monotonic() - t_start) > profile.max_duration_seconds:
                rec.status = "failed"
                rec.error = f"Execution exceeded max duration ({profile.max_duration_seconds}s)."
                rec.add_step("recovery", rec.error, status="timeout")
                sec.terminate_session(rec._runtime_session_id, "timeout")
                return

            if rec.usage["cost_usd"] >= max_cost_usd:
                rec.status = "failed"
                rec.error = f"Execution budget exceeded (${rec.usage['cost_usd']:.4f} >= ${max_cost_usd:.2f})."
                rec.add_step("policy", rec.error, status="blocked")
                sec.terminate_session(rec._runtime_session_id, "budget_exceeded")
                return

            rec._step_counter += 1
            t_turn = time.monotonic()
            try:
                resp = await self._call_gateway_model(rec, tools_payload)
            except Exception as exc:
                rec.status = "failed"
                rec.error = redact_sensitive_text(f"Amazon Ergo inference failed: {exc}")
                rec.add_step("recovery", rec.error, status="failed", latency_ms=(time.monotonic() - t_turn) * 1000)
                sec.terminate_session(rec._runtime_session_id, "inference_error")
                return

            rec.llm_used = True
            usage = resp.get("usage") or {}
            xq = resp.get("x_orquanta") or {}
            turn_cost = float(xq.get("cost_usd") or 0.0)
            rec.usage["model_calls"] += 1
            rec.usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
            rec.usage["completion_tokens"] += int(usage.get("completion_tokens") or 0)
            rec.usage["total_tokens"] += int(usage.get("total_tokens") or 0)
            cached = int((xq.get("usage_details") or {}).get("cached_input_tokens") or 0)
            rec.usage["cached_input_tokens"] += cached
            rec.usage["cost_usd"] = round(rec.usage["cost_usd"] + turn_cost, 6)
            rec.usage["usage_source"] = (xq.get("usage_details") or {}).get("usage_source") or xq.get("usage_source") or "gateway"

            msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
            assistant_text = str(msg.get("content") or "")
            tool_calls = msg.get("tool_calls") or []

            assistant_record: Dict[str, Any] = {"role": "assistant", "content": assistant_text}
            if tool_calls:
                assistant_record["tool_calls"] = tool_calls
            rec._messages.append(assistant_record)

            rec.add_step(
                "model_turn",
                f"Ergo turn {rec._step_counter}: {len(tool_calls)} tool call(s) requested.",
                latency_ms=(time.monotonic() - t_turn) * 1000,
                cost_usd=turn_cost,
                details={"finish_reason": ((resp.get("choices") or [{}])[0]).get("finish_reason")},
            )

            if not tool_calls:
                # Model finished reasoning and returned final response
                redacted_final = redact_sensitive_text(assistant_text)
                rec.status = "completed"
                rec.final_report = {
                    "summary": redacted_final,
                    "execution_mode": rec.execution_mode,
                    "model_id": rec.model_id,
                    "proposed_actions": rec.proposed_actions,
                    "usage": rec.usage,
                }
                rec.add_step("complete", f"Completed in {rec._step_counter} model turn(s) and {rec.usage['tool_calls']} tool call(s).")
                sec.terminate_session(rec._runtime_session_id, "completed")
                self._audit(
                    profile.agent_id,
                    "ergo_execution_complete",
                    f"Completed execution {rec.execution_id}",
                    {"execution_id": rec.execution_id, "usage": rec.usage},
                    "completed",
                    cost_impact=rec.usage["cost_usd"],
                )
                try:
                    from ..database.persistence import record_metering_event
                    record_metering_event(
                        organization_id=rec.organization_id,
                        user_id=rec.user_id,
                        idempotency_key=f"agent:{rec.execution_id}:exec",
                        resource_type="agent_execution",
                        resource_id=rec.execution_id,
                        provider="ergo_runtime",
                        quantity=float(rec.usage.get("total_tokens") or rec._step_counter or 1),
                        unit="tokens" if rec.usage.get("total_tokens") else "steps",
                        provider_cost_usd=float(rec.usage.get("cost_usd") or 0.0),
                        customer_cost_usd=float(rec.usage.get("cost_usd") or 0.0),
                        metadata={"agent_id": profile.agent_id, "model_id": rec.model_id},
                    )
                except Exception:
                    pass
                return

            # Execute requested tool calls sequentially within this turn
            for tc in tool_calls:
                fn = tc.get("function") or {}
                tool_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments", "{}")
                call_id = str(tc.get("id") or f"call_{uuid.uuid4().hex[:8]}")

                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except json.JSONDecodeError:
                    parsed_args = None

                # 1. Explicit allowlist check
                if tool_name not in profile.permitted_tools or tool_name not in self._tools:
                    err_msg = f"Tool '{tool_name}' is not permitted for agent '{profile.agent_id}'."
                    rec.add_step("policy", err_msg, status="blocked", tool_name=tool_name)
                    self._audit(profile.agent_id, "tool_denied", err_msg, {"tool": tool_name, "execution_id": rec.execution_id}, "blocked", approved=False)
                    rec._messages.append({
                        "role": "tool",
                        "tool_call_id": call_id,
                        "is_error": True,
                        "content": json.dumps({"error": err_msg}),
                    })
                    rec.status = "blocked"
                    rec.error = err_msg
                    sec.terminate_session(rec._runtime_session_id, "unauthorized_tool_request")
                    return

                tool_def = self._tools[tool_name]
                if parsed_args is None:
                    err_msg = f"Invalid JSON arguments for tool '{tool_name}'."
                    rec.add_step("tool_call", err_msg, status="failed", tool_name=tool_name)
                    rec._messages.append({"role": "tool", "tool_call_id": call_id, "is_error": True, "content": json.dumps({"error": err_msg})})
                    continue

                try:
                    validated_args = _validate_tool_arguments(tool_def.parameters, parsed_args)
                except ValueError as exc:
                    err_msg = f"Schema validation failed for '{tool_name}': {exc}"
                    rec.add_step("tool_call", err_msg, status="failed", tool_name=tool_name)
                    rec._messages.append({"role": "tool", "tool_call_id": call_id, "is_error": True, "content": json.dumps({"error": err_msg})})
                    continue

                # 2. Loop detection
                sig = hashlib.sha256(
                    f"{tool_name}:{json.dumps(validated_args, sort_keys=True)}".encode()
                ).hexdigest()
                if len(rec._call_history_hashes) >= 1 and rec._call_history_hashes[-1] == sig:
                    err_msg = f"Loop detected: repeated identical call to '{tool_name}'."
                    rec.status = "failed"
                    rec.error = err_msg
                    rec.add_step("recovery", err_msg, status="blocked", tool_name=tool_name)
                    sec.terminate_session(rec._runtime_session_id, "loop_detected")
                    return
                if rec._call_history_hashes.count(sig) >= 2:
                    err_msg = f"Loop detected: '{tool_name}' exceeded identical-call threshold."
                    rec.status = "failed"
                    rec.error = err_msg
                    rec.add_step("recovery", err_msg, status="blocked", tool_name=tool_name)
                    sec.terminate_session(rec._runtime_session_id, "loop_detected")
                    return
                rec._call_history_hashes.append(sig)

                # 3. Runtime tool-call authorization
                auth_rec = sec.authorize_tool_call(
                    session_id=rec._runtime_session_id,
                    tool_id=tool_name,
                    tool_name=tool_name,
                    action="invoke",
                    inputs=validated_args,
                    is_high_impact=tool_def.requires_approval,
                )
                if auth_rec.blocked_reason:
                    rec.status = "failed"
                    rec.error = auth_rec.blocked_reason
                    rec.add_step("policy", auth_rec.blocked_reason, status="blocked", tool_name=tool_name)
                    sec.terminate_session(rec._runtime_session_id, "tool_limit_reached")
                    return

                # 4. Human approval gate for high-impact tools
                if tool_def.requires_approval:
                    gov_engine = get_governance_engine()
                    justification = f"Agent '{profile.display_name}' requested high-impact tool '{tool_name}'."
                    gov_dec = gov_engine.evaluate(
                        actor_id=rec.user_id,
                        tenant_id=rec.organization_id,
                        operation_type="tool_execute",
                        resource_id=f"{rec.execution_id}:{tool_name}",
                        resource_type="tool",
                        context={
                            "is_high_impact": True,
                            "risk_level": "HIGH",
                            "justification": justification,
                            "execution_id": rec.execution_id,
                            "tool_name": tool_name,
                            "arguments": validated_args,
                        },
                    )
                    approval_id = gov_dec.approval_request_id or gov_dec.result_id
                    rec.status = "awaiting_approval"
                    rec.pending_approval = {
                        "approval_id": approval_id,
                        "tool_name": tool_name,
                        "tool_call_id": call_id,
                        "arguments": json.loads(redact_sensitive_text(json.dumps(validated_args))),
                        "reason": justification,
                        "requested_at": _now_iso(),
                    }
                    rec._pending_tool_call = {
                        "call_id": call_id,
                        "tool_name": tool_name,
                        "validated_args": validated_args,
                        "auth_record_id": auth_rec.record_id,
                        "approval_id": approval_id,
                    }
                    rec.add_step(
                        "approval_gate",
                        f"Paused awaiting human approval ({approval_id}) for '{tool_name}'.",
                        status="awaiting_approval",
                        tool_name=tool_name,
                        details={"approval_id": approval_id},
                    )
                    self._audit(
                        profile.agent_id,
                        "ergo_approval_requested",
                        justification,
                        {"execution_id": rec.execution_id, "approval_id": approval_id, "tool_name": tool_name},
                        "awaiting_approval",
                        approved=False,
                    )
                    return

                # 5. Execute allowed tool safely
                await self._execute_single_tool(rec, tool_def, validated_args, call_id, auth_rec.record_id, ctx)

        # Max steps exhausted
        rec.status = "failed"
        rec.error = f"Execution exceeded bounded step budget ({max_steps} steps)."
        rec.add_step("recovery", rec.error, status="failed")
        sec.terminate_session(rec._runtime_session_id, "max_steps_exceeded")

    async def _execute_single_tool(
        self,
        rec: ErgoExecutionRecord,
        tool_def: ErgoToolDefinition,
        validated_args: Dict[str, Any],
        call_id: str,
        auth_record_id: str,
        ctx: ExecutionContext,
    ) -> None:
        sec = get_agent_runtime()
        t_tool = time.monotonic()
        try:
            raw_out = await tool_def.handler(validated_args, ctx)
            dur_ms = (time.monotonic() - t_tool) * 1000
            serialized = json.dumps(raw_out, default=str)
            redacted_str = redact_sensitive_text(serialized)
            inj = sec.assess_injection_risk(redacted_str, InputSource.TOOL_RESPONSE)
            sec.record_tool_execution(auth_record_id, redacted_str[:400], dur_ms, 0.0, rec._runtime_session_id)
            rec.usage["tool_calls"] += 1

            log_entry = {
                "tool_name": tool_def.name,
                "arguments": json.loads(redact_sensitive_text(json.dumps(validated_args))),
                "output_preview": redacted_str[:1500],
                "injection_risk": inj.risk.value,
                "duration_ms": round(dur_ms, 2),
                "status": "success",
                "timestamp": _now_iso(),
            }
            rec.tool_logs.append(log_entry)
            if isinstance(raw_out, dict) and raw_out.get("proposed_action"):
                rec.proposed_actions.append(raw_out["proposed_action"])

            rec.add_step(
                "tool_call",
                f"Executed '{tool_def.name}' ({round(dur_ms, 1)}ms).",
                tool_name=tool_def.name,
                latency_ms=dur_ms,
                details={"injection_risk": inj.risk.value},
            )
            self._audit(
                rec.agent_id,
                f"tool:{tool_def.name}",
                f"Executed {tool_def.name}",
                {"execution_id": rec.execution_id, "duration_ms": round(dur_ms, 1)},
                "success",
            )

            envelope = {
                "untrusted_tool_output": True,
                "source": tool_def.name,
                "injection_warning": inj.risk.value if inj.risk != InjectionRisk.NONE else None,
                "result": json.loads(redacted_str),
            }
            rec._messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": json.dumps(envelope),
            })
        except Exception as exc:
            dur_ms = (time.monotonic() - t_tool) * 1000
            err_text = redact_sensitive_text(str(exc))
            rec.tool_logs.append({
                "tool_name": tool_def.name,
                "status": "error",
                "error": err_text,
                "duration_ms": round(dur_ms, 2),
                "timestamp": _now_iso(),
            })
            rec.add_step("tool_call", f"Tool '{tool_def.name}' failed: {err_text}", status="failed", tool_name=tool_def.name, latency_ms=dur_ms)
            rec._messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "is_error": True,
                "content": json.dumps({"error": err_text}),
            })

    async def approve_execution(
        self,
        execution_id: str,
        *,
        approver_id: str,
        organization_id: str,
        approver_role: str = "admin",
        workspace_root: str = "",
    ) -> ErgoExecutionRecord:
        rec = self._executions.get(execution_id)
        if rec is None:
            raise ValueError(f"Execution '{execution_id}' not found.")
        if approver_role not in ("admin", "superadmin") and rec.organization_id != organization_id:
            raise PermissionError("Cross-tenant approval denied.")
        if rec.status != "awaiting_approval" or not rec._pending_tool_call:
            raise ValueError(f"Execution '{execution_id}' is not awaiting approval (status={rec.status}).")

        pending = rec._pending_tool_call
        gov_engine = get_governance_engine()
        # Human approver identity verified strictly inside approve_request()
        gov_engine.approve_request(
            pending["approval_id"],
            approver_id=approver_id,
        )

        profile = self._profiles[rec.agent_id]
        tool_def = self._tools[pending["tool_name"]]
        ctx = ExecutionContext(
            execution_id=rec.execution_id,
            trace_id=rec.trace_id,
            agent_id=rec.agent_id,
            user_id=rec.user_id,
            organization_id=rec.organization_id,
            user_role=approver_role,
            model_id=rec.model_id,
            workspace_root=workspace_root,
        )

        rec.status = "running"
        rec.pending_approval = None
        rec._pending_tool_call = None
        rec.add_step(
            "approval_gate",
            f"Approved '{tool_def.name}' by human approver {approver_id}.",
            status="approved",
            tool_name=tool_def.name,
        )
        self._audit(
            rec.agent_id,
            "ergo_execution_approved",
            f"Human {approver_id} approved {tool_def.name}",
            {"execution_id": rec.execution_id, "approval_id": pending["approval_id"]},
            "approved",
        )

        await self._execute_single_tool(
            rec,
            tool_def,
            pending["validated_args"],
            pending["call_id"],
            pending["auth_record_id"],
            ctx,
        )
        await self._drive_loop(
            rec,
            profile,
            ctx,
            max_steps=profile.max_steps,
            max_cost_usd=profile.max_cost_usd,
        )
        return rec

    async def reject_execution(
        self,
        execution_id: str,
        *,
        approver_id: str,
        organization_id: str,
        approver_role: str = "admin",
        reason: str = "Rejected by human reviewer.",
    ) -> ErgoExecutionRecord:
        rec = self._executions.get(execution_id)
        if rec is None:
            raise ValueError(f"Execution '{execution_id}' not found.")
        if approver_role not in ("admin", "superadmin") and rec.organization_id != organization_id:
            raise PermissionError("Cross-tenant rejection denied.")
        if rec.status != "awaiting_approval" or not rec._pending_tool_call:
            raise ValueError(f"Execution '{execution_id}' is not awaiting approval.")

        pending = rec._pending_tool_call
        get_governance_engine().reject_request(pending["approval_id"], rejector_id=approver_id, reason=reason)
        rec.status = "blocked"
        rec.error = redact_sensitive_text(reason)
        rec.pending_approval = None
        rec._pending_tool_call = None
        rec.add_step("approval_gate", f"Rejected by {approver_id}: {rec.error}", status="rejected", tool_name=pending["tool_name"])
        self._audit(rec.agent_id, "ergo_execution_rejected", rec.error, {"execution_id": rec.execution_id}, "rejected", approved=False)
        get_agent_runtime().terminate_session(rec._runtime_session_id, "rejected")
        return rec

    def cancel_execution(
        self,
        execution_id: str,
        *,
        user_id: str,
        organization_id: str,
        role: str = "developer",
    ) -> ErgoExecutionRecord:
        rec = self.get_execution(execution_id, user_id=user_id, organization_id=organization_id, role=role)
        if rec is None:
            raise ValueError(f"Execution '{execution_id}' not found.")
        rec.cancelled = True
        if rec.status in ("running", "awaiting_approval"):
            rec.status = "cancelled"
            rec.error = "Cancelled by caller."
            rec.add_step("complete", "Execution cancelled.", status="cancelled")
            get_agent_runtime().terminate_session(rec._runtime_session_id, "cancelled")
        return rec
