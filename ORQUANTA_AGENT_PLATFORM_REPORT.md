# ORQUANTA 2.0 — AGENT PLATFORM REPORT

**Date:** 2026-12-07  
**Modules Audited:** `v4/agents/{master_orchestrator,scheduler_agent,cost_optimizer_agent,healing_agent,safety_governor,ergo_agent_runtime,audit_agent}.py`, `v4/security/agent_runtime.py`, `v4/api/routers/{goals,agents,admin,audit,trust_centre}.py`

---

## 1. Agent Subsystem Verification Matrix

| Agent / Component | Core Responsibilities | API & Persistence | Safety & Isolation Controls | Classification |
|---|---|---|---|---|
| **Master Orchestrator** (`MasterOrchestrator`) | Goal validation, ReAct decomposition, specialist coordination | `POST/GET /api/v1/goals`, `GET /api/v1/agents`; persisted in `goals` & `jobs` | `organization_id` tenant scoping (`404` on cross-org lookup), rate limiting | **LOCALLY VERIFIED** (`test_orchestrator.py`, `test_phase2_hardening.py`) |
| **Scheduler Agent** (`SchedulerAgent`) | Priority scoring, VRAM bin-packing (`GPUBin`), preemption | Dispatched via goals/jobs & Celery `execute_gpu_job`; `jobs` + `job_events` | Lease generation fencing (`claim_job_lease`), partial-provision cleanup | **LOCALLY VERIFIED** (`test_agents.py`, `test_staging_durable_flow.py`) |
| **Cost Optimizer Agent** (`CostOptimizerAgent`) | Spot comparison, cost forecast, budget tracking | `GET /api/v1/pricing`, `GET /api/v1/agents` | Pre-provision spend estimates & organization daily caps | **LOCALLY VERIFIED** (`test_agents.py`) |
| **Healing Agent** (`HealingAgent`) | Rolling z-score anomaly checks, OOM/thermal remediation + Celery reconciler | `GET /api/v1/agents`; Celery `reconcile_stuck_jobs` / `reconcile_deployments` | Verifies termination via `verify_terminated()` before cleanup | **LOCALLY VERIFIED** (`test_agents.py`, `test_phase2_hardening.py`) |
| **Safety Governor** (`SafetyGovernor`) | `authorize_and_run()`, `SAFETY_MAX_DAILY_SPEND_USD`, emergency kill switch | `POST /api/v1/admin/emergency-stop` (`CONFIRM_EMERGENCY_STOP`), `GET /api/v1/admin/safety/status`, `GET /api/v1/audit/spend` | Admin-only kill switch blocks both agents and `/v1/chat/completions`; note `_daily_spend` is per-process memory alongside DB `daily_incurred_spend_usd` | **LOCALLY VERIFIED** (`test_safety.py`, `test_cto_hardening_regression.py`) |
| **Amazon Ergo Agent Runtime** (`ErgoAgentRuntime`) | Governed multi-step coding/DevOps/GPU/workflow execution | `GET /api/v1/agents/ergo/profiles`, `POST /api/v1/agents/ergo/execute`; `metering_ledger` | Tool allowlists, loop detection, prompt-injection assessment, secret redaction, human approval gates, `agent:{id}:exec` metering | **LOCALLY VERIFIED** (`test_amazon_ergo_integration.py`, `test_phase2_hardening.py`) |
