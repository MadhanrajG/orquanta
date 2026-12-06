# ORQUANTA EXECUTION STATUS

> Single source of truth. Statuses: IMPLEMENTED / LOCALLY VERIFIED / CI VERIFIED /
> STAGING VERIFIED / LIVE INTEGRATION VERIFIED / BLOCKED / NOT IMPLEMENTED.
> A green test suite does NOT imply staging- or production-readiness.

## 1. Current branch and commit
- Branch: `uiux/premium-redesign` (pushed to `origin`).
- Latest commit: `f7b4ece` (product fixes). Prior green: `b43b4bb`.
- Open PR: #3 → `main` (https://github.com/MadhanrajG/orquanta/pull/3). NOT merged.

## 2. Implemented features (code exists)
- Auth: register/login/JWT (HS256, iss/aud/jti), PBKDF2 hashing, fail-closed revocation — IMPLEMENTED.
- Frontend `/login` route + protected-route redirect + authed redirect — IMPLEMENTED (was missing).
- Provider adapters (groq/bedrock/mock/ergo + gemini/openrouter/cloudflare/ollama) — IMPLEMENTED.
- GPU job lifecycle (provision/persist/state/monitor/terminate/reconcile) — IMPLEMENTED (jobs).
- Inference gateway (routing, streaming, usage, error normalization) — IMPLEMENTED.
- SOC2 control evidence (12 controls) + admin endpoint — IMPLEMENTED.
- Observability: OTLP traces/metrics, GPU telemetry, Sentry — IMPLEMENTED.
- PWA, i18n (en/es), GDPR consent + data-subject rights, support tickets — IMPLEMENTED.

## 3. Verified end-to-end workflows
- Login/registration E2E (Playwright): form renders → register → redirect `/app/dashboard` → token stored → 0 console errors — LOCALLY VERIFIED.
- Full browser journeys A–F (Playwright + live uvicorn + built SPA): register→login→API key create/revoke, GPU cloud + local job, Model Hub playground inference, Goals→Agent Monitor, RAG upload/search/delete, Cost/Billing/Free Tier — LOCALLY VERIFIED (1 passed).
- Frontend served by FastAPI from repo root AND foreign cwd; `/`, `/app/`, `/app/*` → 200 HTML; `/app/assets/*` → 200 JS; `/api/*` unknown → 404 (not index.html) — LOCALLY VERIFIED.
- Provider `resolve_credentials` for gemini/openrouter/cloudflare/ollama — LOCALLY VERIFIED (no TypeError).

## 4. Actual defects fixed
- CRITICAL: `LoginPage` defined but unrouted; ProtectedRoutes redirected to public `/`; LandingPage CTAs → non-existent `/app` (NotFound). Auth was unusable. Fixed + E2E verified.
- HIGH: 4 adapters threw `TypeError` in `resolve_credentials` (invalid dataclass kwargs), breaking platform-key inference. Fixed.
- HIGH: `GpuCloudPage.stopDeployment` ignored `res.ok` (failed stop looked successful). Fixed to surface errors.
- HIGH: Dashboard WebSocket never reconnected after drop. Fixed with 3s backoff.
- HIGH (security): cross-tenant leak on model deployments — list/get/delete exposed other orgs' deployments. Now tenant-scoped + 404 on mismatch; verified by integration test.
- (Prior) SPA fallback serving index.html for API paths — fixed earlier (`e01a5cc`), re-verified.
- Test infra: real browser E2E journeys A–F now pass (consent/onboarding handled via returning-user state).

## 5. Test results
- Frontend: 36/36 (`npm test`); production build clean.
- Backend FULL suite (local, SQLite): **901 passed, 35 skipped, 0 failed** (13m12s), incl. real browser journeys A–F.
- Backend inference: 56/56 (batch_2, phase_1_7, real_inference_1_8).
- Backend targeted: soc2, soc2_endpoint, spa_fallback, security_scan, support, oidc, inference_smoke, migration_roundtrip, gpu_telemetry — green.
- CI: re-running on `459a26c` (prior commits green).

## 6. Remaining implementation gaps (internal, NOT DONE)
- Model-deploy readiness is STUB: real deployments never start vLLM/SGLang and stay `provisioning`; `instance_id` not persisted (deployment_reconciler skips them). — NOT IMPLEMENTED.
- Deployment DELETE does not terminate the backing GPU (orphan billing risk). — NOT IMPLEMENTED.
- Cross-tenant read scoping gaps: `deployment_store.get/load_all`, `persistence.py` jobs list, some `job_db` lookups lack org filter. — PARTIAL: model-deploy API list/get/delete now tenant-isolated (LOCALLY VERIFIED); `load_all_jobs`/`load_all` are startup-restore/reconciler system paths (not user-facing); `job_db` org-less id/lease fallbacks remain.
- Per-tenant budget gate uses a global static value, not real remaining quota. — PARTIAL.
- Benchmark router reads wrong store/fields; live endpoints never benchmarked. — NOT IMPLEMENTED.
- Frontend polish: `alert()`-only emergency stop / TrustCentre errors; AgentMonitor swallows fetch errors; `/forgot-password` link unrouted. — NOT IMPLEMENTED.

## 7. External blockers and required owner actions
- `GROQ_API_KEY` / approved live inference credential — BLOCKED.
- Approved paid GPU provider credentials — BLOCKED.
- Staging/production infra (Render) + Cloudflare/DNS authorization — BLOCKED.
- Live payment provider (Stripe) + legal review (Terms/Privacy/DPA) — BLOCKED.
- Independent penetration test — BLOCKED.
- Physical Android/iOS device QA — BLOCKED.

## 8. Deployment readiness
- Code: LOCALLY VERIFIED. CI: green on prior commits; re-running on `f7b4ece`.
- Staging: NOT DEPLOYED. Production: NOT READY (external blockers + internal gaps above).

## 9. Security and operational risks
- Cross-tenant read scoping gaps (section 6) — HIGH until fixed.
- Orphan GPU billing on deployment delete — HIGH.
- Mock provider objects not self-labelled (latent) — LOW.
- Secrets encrypted at rest (Fernet), never logged — OK.

## 10. Exact next action
1. Confirm CI green on `f7b4ece`; if red, read logs and fix.
2. Fix cross-tenant read scoping (deployment_store/persistence/job_db) at integration level.
3. Implement model-deploy readiness + GPU termination on delete (persist instance_id).
4. Obtain credentials/infra authorization to move from LOCALLY VERIFIED → STAGING/LIVE VERIFIED.