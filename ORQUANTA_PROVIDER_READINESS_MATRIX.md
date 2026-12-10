# ORQUANTA 2.0 — PROVIDER & AGENT SAFETY READINESS MATRIX

**Timestamp:** `2026-12-10T07:03Z`  
**Public Beta Safety Flags Enforced:** `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false` (prod)

## 1. GPU Provider Adapter Matrix
Sources: [capability_registry.py](file:///c:/ai-gpu-cloud/v4/providers/capability_registry.py), [provider_health.py](file:///c:/ai-gpu-cloud/v4/execution/provider_health.py), [runpod_provider.py](file:///c:/ai-gpu-cloud/v4/providers/runpod_provider.py)

| Provider | Implemented in Code | Unit-Tested / Mock-Tested | Health Check Depth | Live Sandbox / Real Provision & Terminate | Current Beta Status |
|---|---|---|---|---|---|
| **RunPod** (`RunPodProvider`) | **Yes** (`list_instances`, `spin_up`, `terminate`, `verify_terminated`, `get_spot_prices`) | **Yes** (adapter + lifecycle tests) | Full SDK check (`rp.get_pods()`, `rp.get_gpu()`) when `RUNPOD_API_KEY` set | **Not Verified Live** (key not configured; `USE_REAL_PROVIDERS=false`) | `UNAVAILABLE` (Reference catalog only) |
| **Lambda Labs** (`LambdaLabsProvider`) | **Yes** | **Yes** | REST `GET /api/v1/instance-types` when `LAMBDA_LABS_API_KEY` set | **Not Verified Live** | `UNAVAILABLE` (Reference catalog only) |
| **CoreWeave** (`CoreWeaveProvider`) | **Yes** | **Yes** | Env key check only (`COREWEAVE_API_KEY`) — full health check noted not yet implemented | **Not Verified Live** | `UNAVAILABLE` |
| **AWS EC2** (`AWSProvider`) | **Yes** | **Yes** | Env key check only (`AWS_ACCESS_KEY_ID` + `SECRET`) — full health check not yet implemented | **Not Verified Live** | `UNAVAILABLE` |
| **Google Cloud (GCP)** (`GCPProvider`) | **Yes** | **Yes** | Env key check only (`GCP_PROJECT_ID` / credentials) — full health check not yet implemented | **Not Verified Live** | `UNAVAILABLE` |
| **Microsoft Azure** (`AzureProvider`) | **Yes** | **Yes** | Env key check only (`AZURE_SUBSCRIPTION_ID`) — full health check not yet implemented | **Not Verified Live** | `UNAVAILABLE` |

## 2. Agent, Job & Safety Enforcement Controls
- **Execution Gates ([durable_pipeline.py](file:///c:/ai-gpu-cloud/v4/execution/durable_pipeline.py)):** Every GPU submission checks `SafetyGovernor.is_stopped` (emergency stop), `PolicyEnforcer.enforce()`, and `auto_approve_limit` before creating a `queued` (or `pending_approval`) DB row, enforcing idempotency keys and org scoping.
- **Celery Execution Safety ([tasks.py](file:///c:/ai-gpu-cloud/v4/execution/tasks.py)):** Checks `USE_REAL_PROVIDERS` dynamically (`_is_mock_mode`), enforces lease generation matching (`expected_generation`) + `SoftTimeLimitExceeded`, prevents duplicate provisioning once `provider_job_id` is set, and logs permanent exhaustion to `orquanta:dlq` + PostgreSQL `job_events` + `audit_log`.
- **Reconciler Safety ([reconciler.py](file:///c:/ai-gpu-cloud/v4/execution/reconciler.py)):** 60s Beat task reconciles stuck jobs (>30m), verifies worker lease ownership before extending leases in real mode, or auto-fails stuck mock jobs cleanly.
- **Public Beta Policy:** No paid GPU instances or paid inference calls can start while `USE_REAL_PROVIDERS=false` and `USE_REAL_INFERENCE=false`.
