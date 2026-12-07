# ORQUANTA 2.0 — GPU PROVIDER LAUNCH REPORT

**Date:** 2026-12-07  
**Registry & Adapters:** `v4/providers/capability_registry.py`, `v4/providers/base_provider.py`, `v4/providers/provider_router.py`, `v4/api/routers/pricing.py`, `v4/api/routers/provider_health.py`

---

## 1. Launch Readiness by Provider

| Provider | Implemented | Configured (Local Dev) | Pricing Source (`GET /api/v1/pricing`) | Termination Verification | Staging / Live Launch Status |
|---|---|---|---|---|---|
| **RunPod** (`runpod`) | Yes | No (`RUNPOD_API_KEY` unset) | Public GraphQL (`api.runpod.io/graphql`) when reachable, else Reference Fallback (`is_live=False`) | `BaseGPUProvider.verify_terminated()` + `RunPodProvider.get_instance_status()` dict unpack | **LOCALLY VERIFIED** (mock); live launch **REQUIRES EXTERNAL ACCESS** (`RUNPOD_API_KEY` + `USE_REAL_PROVIDERS=true`) |
| **Lambda Labs** (`lambda`) | Yes | No (`LAMBDA_LABS_API_KEY` unset) | Reference Catalog Fallback (`is_live=False`) until key supplied | `LambdaLabsProvider.get_instance_status()` + `verify_terminated()` | **LOCALLY VERIFIED** (mock); live launch **REQUIRES EXTERNAL ACCESS** |
| **CoreWeave** (`coreweave`) | Yes | No (`COREWEAVE_API_KEY` unset) | **Pricing unavailable** (no public unauthenticated feed) | `verify_terminated()` contract; added to `provider_health.py` | **IMPLEMENTED** / **LOCALLY VERIFIED** (health check); live launch **REQUIRES EXTERNAL ACCESS** |
| **AWS EC2** (`aws`) | Yes | No (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` unset) | Reference on-demand benchmark only (`is_live=False`) | `verify_terminated()` contract | **IMPLEMENTED**; live launch **REQUIRES EXTERNAL ACCESS** |
| **Google Cloud** (`gcp`) | Yes | No (`GOOGLE_APPLICATION_CREDENTIALS` / `GCP_PROJECT_ID` unset) | **Pricing unavailable** | `verify_terminated()` contract | **IMPLEMENTED**; live launch **REQUIRES EXTERNAL ACCESS** |
| **Microsoft Azure** (`azure`) | Yes | No (`AZURE_SUBSCRIPTION_ID` unset) | **Pricing unavailable** | `verify_terminated()` contract | **IMPLEMENTED**; live launch **REQUIRES EXTERNAL ACCESS** |

---

## 2. Hardening Completed for Global Launch

- `GET /api/v1/pricing/capabilities` exposes explicit 8-state flags (`IMPLEMENTED`, `CONFIGURED`, `AUTHENTICATED`, `INVENTORY AVAILABLE`, `PRICING AVAILABLE`, `PROVISIONING VERIFIED`, `TERMINATION VERIFIED`, `UNAVAILABLE`) per provider.
- Fixed `LandingPage.jsx` field bindings (`gpu_model`, `price_per_hr`, `currency`, `region`, `availability`, `data_source`, `updated_at`) and added loading/empty/stale/error UI states.
- Fixed `RunPodProvider.get_pod_status()` dict-vs-string comparison across `reconciler.py` and `deployment_reconciler.py`, plus partial-provision orphan cleanup in `tasks.py` and `verify_terminated()` return status in `durable_pipeline.cancel_durable_job()` and `inference.api_delete_deployment()`.
- Budget limits, daily caps, organization isolation, and admin emergency stop are enforced before/during provisioning (`job_db.daily_incurred_spend_usd`, `SafetyGovernor`).

---

## 3. Launch Gate Before Enabling `USE_REAL_PROVIDERS=true`

- Inject owner-approved provider keys (start with RunPod + capped staging daily budget) into secret manager, enable Celery Worker & Beat reconcilers (`reconcile-stuck-jobs` 60s, `reconcile-deployments` 300s), and execute a capped staging create -> ready -> `verify_terminated()` lifecycle check (**REQUIRES EXTERNAL ACCESS**).
