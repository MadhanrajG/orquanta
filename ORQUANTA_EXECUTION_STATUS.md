# ORQUANTA EXECUTION STATUS

> Single source of truth. Statuses: IMPLEMENTED / LOCALLY VERIFIED / CI VERIFIED /
> STAGING VERIFIED / LIVE INTEGRATION VERIFIED / BLOCKED / NOT IMPLEMENTED.
> A green test suite does NOT imply staging- or production-readiness.

## 1. Current branch and commit
- Branch: `uiux/premium-redesign` (pushed to `origin`).
- Latest commit: `ebd4f9a` (migration test alignment). This session: `885e466` deployment org persistence, `a1940e7` job idempotency tenant scoping, `c3e9641` GPU termination on delete, `d94091f` frontend serving test, `5097b48` per-tenant budget gate.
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
- HIGH (security): deployment records lacked `organization_id` in schema/store — added column + alembic 012 + scoped `deployment_store.get/load_all`; in-process list/get/delete filtered by org — LOCALLY VERIFIED.
- HIGH (security): job idempotency was global — now per-tenant composite unique `ix_jobs_org_idem(organization_id, idempotency_key)` (alembic 013); `create_job` idempotency SELECT scoped by org — LOCALLY VERIFIED (no cross-org job return; same key allowed across orgs).
- HIGH: deployment DELETE did not terminate the backing GPU (orphan billing). Real deployments now call `cancel_durable_job` → `_safe_terminate`; status `stopped` only on success (termination=requested), else `stopping` (termination=pending) for reconciler retry — never claims confirmed termination falsely. LOCALLY VERIFIED.
- MEDIUM: no per-tenant budget enforcement before provisioning. Added `v4/inference/budget.py`: projects 24h committed burn (active real deployments + candidate) vs `ORQUANTA_ORG_DAILY_BUDGET_USD` (fallback `SAFETY_MAX_DAILY_SPEND_USD`; `0`/empty disables); rejects with HTTP 402 `budget_exceeded` before any provider resource is created — LOCALLY VERIFIED.
- (Prior) SPA fallback serving index.html for API paths — fixed earlier (`e01a5cc`), re-verified.
- Test infra: real browser E2E journeys A–F now pass (consent/onboarding handled via returning-user state); real-asset SPA serving test added (`test_frontend_serving.py`) + `ORQUANTA_FRONTEND_DIST` override.

## 5. Test results
- Frontend: 36/36 (`npm test`); production build clean.
- Backend FULL suite (local, SQLite): **901 passed, 35 skipped, 0 failed** (prior baseline).
- Backend targeted this session: deployment_budget (5), deployment_lifecycle (3), deployment_tenant_isolation, deployment_store_tenant (5), job_idem_tenant (3), frontend_serving (4), migration_roundtrip, migration_verification (2) — all green (28 + 2).
- Broad regression (`-k "inference or deployment or job or execution or budget or migration"`): 193 passed, 11 skipped (after migration-verification alignment).
- Security scan (`security_scan.py --strict`): bandit + pip-audit + npm audit all PASS.
- CI: green on `2420075`; re-running on new commits.

## 6. Remaining implementation gaps (internal, NOT DONE)
- Model-deploy readiness is STUB: real deployments never start vLLM/SGLang and stay `provisioning`; `instance_id` not persisted (deployment_reconciler skips them). — NOT IMPLEMENTED (BLOCKED on provider creds for live verification).
- Real GPU provisioning/termination end-to-end against a live provider — BLOCKED (no paid credentials); termination wiring implemented + mock-verified only.
- Cross-tenant read scoping: `deployment_store` now org-scoped; `load_all_jobs`/`load_all` are startup-restore/reconciler system paths (not user-facing); `job_db` org-less id/lease fallbacks remain. — PARTIAL.
- Per-tenant budget gate is a PROJECTION of committed burn, not a ledger of incurred cost; real spend accounting still needed. — PARTIAL.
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
- Code: LOCALLY VERIFIED. CI: green on prior commits; re-running on `ebd4f9a`.
- Staging: NOT DEPLOYED. Production: NOT READY (external blockers + internal gaps above).

## 9. Security and operational risks
- Model-deploy readiness stub / live GPU provisioning unverified — HIGH until real provider E2E.
- Orphan GPU billing on deployment delete — MITIGATED (termination requested on delete; pending state retried by reconciler) but not live-verified.
- Per-tenant budget is projection-based, not incurred-cost ledger — MEDIUM.
- Mock provider objects not self-labelled (latent) — LOW.
- Secrets encrypted at rest (Fernet), never logged — OK.

## 10. Exact next action
1. Confirm CI green on `ebd4f9a`; if red, read logs and fix.
2. Implement model-deploy readiness (start vLLM/SGLang, poll /health, persist instance_id) — needs provider creds to verify live.
3. Replace projection budget with real incurred-cost accounting (job cost ledger → org daily spend).
4. Obtain credentials/infra authorization to move from LOCALLY VERIFIED → STAGING/LIVE VERIFIED; then merge PR #3 (merge NOT yet authorized).