# ORQUANTA 2.0 — COMPLETE TECHNICAL AUDIT

**Audit Date:** 2026-12-08T00:46+05:30 (`2026-12-07T19:16Z`)  
**Repository:** `MadhanrajG/orquanta` (`c:\ai-gpu-cloud`)  
**Audited Main Baseline:** `f3524233214f4a5b1f358b12ad5980c819b521c4` (PR `#3` & PR `#4` merged) + latest verified remediation on `uiux/premium-redesign`  
**Scope:** 445 non-vendor files across `v4/` plus edge/deployment manifests (`worker.js`, `wrangler.toml`, `landing_page.js`, `Dockerfile`, `render.yaml`, `docker-compose.prod.yml`, `.github/workflows/`).

---

## 1. Repository & Runtime Inventory

| Plane | Key Modules | Classification | Verified Evidence |
|---|---|---|---|
| **Edge & Marketing (`/`)** | `worker.js`, `landing_page.js`, `wrangler.toml`, `LandingPage.jsx` | **LIVE** (Edge `/`), **PARTIALLY IMPLEMENTED** (pricing/catalog rely on mock/reference backend when keys absent) | Live `https://orquanta.com/` returns `HTTP 200` (`13,840` bytes); `/login` (`302` → `/app/login`), `/register` (`302` → `/app/login?mode=register`), Render interstitial stripping verified in Node simulation (`WORKER_SIMULATION_OK`) and live Playwright (`f352423`). |
| **Customer Console (`/app/*`)** | `v4/frontend/src/App.jsx`, `pages/` (33 pages), `components/` (16 components), `sw.js` | **LIVE** (SPA UI served on Cloudflare Pages), **SIMULATED** (AI/GPU/billing actions behind unconfigured backend APIs) | Vite build (`9.86s`, `index` `435.88 kB` / `136.06 kB` gzip), `47/47` contract tests pass, `60/60` files pass `npm run lint`, Playwright Journeys A–F + responsive (`1440`..`320` px) pass locally and in live Chromium. |
| **API Gateway & Auth** | `v4/api/main.py`, `v4/api/middleware/auth.py`, `rate_limit.py`, `routers/` (34 routers) | **LIVE** (Auth/RBAC/JWT/CORS/Rate-Limit locally & CI), **BLOCKED** (Render production cutover stuck at `v1.0.0`) | Live `orquanta-sg.onrender.com` serves `v1.0.0` (`/api/v1/auth/me` → `404`), whereas `main.py` (`f352423` + event-loop health/models cache) achieves `p50=22.66ms` on `/api/health` and `p50=67.21ms` on `/v1/models` locally. |
| **Database & Migrations** | `v4/database/models.py`, `pg_pool.py`, `persistence.py`, `v4/alembic/versions/001`–`015` | **LIVE** (CI PG16 + local SQLite) | Migrations `001`–`015` (`014_metering_ledger_org` → `015_user_email_verification`) pass CI PG16 (`47890079472`) and local round-trip checks. Dedicated S3/R2 artifact storage **NOT IMPLEMENTED**. |
| **Execution & Durable Queues** | `v4/execution/tasks.py`, `pipeline.py`, `reconciler.py`, `celery_app.py` | **CI VERIFIED** (PG16 + Redis7 + Celery Worker/Beat), **BLOCKED** on Render | Celery DLQ (`orquanta:dlq` + `job_events`), reconciler lease/orphan cleanup pass CI PG16+Redis7; Render `orquanta-sg` reports `"redis": false` and has no live worker/beat deployed. |
| **Inference & Model Hub** | `v4/inference/gateway.py`, `bedrock_adapter.py`, `ergo_self_hosted_adapter.py`, `routers/inference.py` | **SIMULATED / DISABLED** (`USE_REAL_INFERENCE=false`), **LIVE** (Model registry/UI catalog) | Honest category separation (`local`, `cloud_inference`, `embedding`, `reranking: 0`, `catalog_deployment_target`); external LLM keys & `USE_REAL_INFERENCE=true` intentionally disabled for public beta. |
| **GPU Cloud Providers** | `v4/providers/runpod_provider.py`, `lambda_labs_provider.py`, `aws_provider.py`, `gcp_provider.py`, `azure_provider.py`, `coreweave_provider.py`, `capability_registry.py` | **SIMULATED / DISABLED** (`USE_REAL_PROVIDERS=false`), **LIVE** (Public RunPod/Vast.ai catalog pricing feed) | 8-state capability matrix (`/api/v1/pricing/capabilities`) reports `PROVISIONING VERIFIED: false` when keys unset; paid provisioning disabled for public beta. |
| **Agentic Runtime & Sandboxing** | `v4/agents/ergo_agent_runtime.py`, `ergo_agents.py`, `safety_governor.py`, `uix_agent.py`, `tool_registry.py` | **PARTIALLY IMPLEMENTED** (Hardened local tools & SafetyGovernor) | Fixed `UIXAgent.apply_patch` missing admin auth & `FRONTEND_SRC` path jail (`v4/api/routers/uix.py:116`, `v4/agents/uix_agent.py:510`) and tightened `_safe_workspace_path` (`.env*`, `.git/`, `*.db`, `*.sqlite*`, `ENV=production` test-tool block). |
| **Billing & Usage Metering** | `v4/billing/stripe_integration.py`, `v4/api/routers/billing.py`, `usage.py`, `BillingPage.jsx` | **SIMULATED / DISABLED** (Stripe fail-closed), **PARTIALLY IMPLEMENTED** (`metering_ledger`) | Signature-verified Stripe router and idempotent `metering_ledger` exist; automated API-request & storage metering emitters **NOT IMPLEMENTED**; live charges disabled until owner approval. |
| **Observability & Compliance** | `v4/api/prometheus_metrics.py`, `v4/infra/prometheus_alerts.yml`, `v4/compliance/soc2.py` | **PARTIALLY IMPLEMENTED** | Prometheus `/metrics` and alerts configured; external Grafana/Alertmanager + formal SOC 2 Type I/II + external pentest **NOT IMPLEMENTED**. |

---

## 2. Critical Technical Findings & Remediations

1. **Render Deployment Split & Cold-Start Interstitial Leak (`P0` / Partially Remediated):**
   - *Root Cause:* `worker.js` previously forwarded Render's HTML `"Application loading"` wake-up screen on API/unmapped routes; `orquanta-sg.onrender.com` remains stuck on `v1.0.0` (`redis: false`), while `orquanta.onrender.com` fails DB DNS (`dpg-d79bpo14tr6s73cqtit0-a`) and runs an outdated frontend (`Crown is not defined`).
   - *Remediation:* Added `isRenderInterstitial()` + `orquantaWarmingResponse()`, multi-origin CORS allow-list, and `/login`/`/register`/`/dashboard` redirects in `worker.js`; raised `App.jsx` auth timeout to `30s`; added `orquanta-app.pages.dev` to `render.yaml` `CORS_ORIGINS`. Render dashboard env/Redis config still required externally.
2. **Synchronous Event-Loop Blocking on `/api/health` & `/v1/models` (`P1` / Fixed):**
   - *Root Cause:* `v4/api/main.py:1605` called `_build_health_data()` synchronously on the asyncio loop (triggering PG/Redis/Ollama/HF/GPU probes on every call), and `v4/api/routers/inference.py:322` ran `list_provider_models()` synchronously on every `/v1/models` request. Measured under `n=60, concurrency=12`: `/api/health` `p50=17.5s` and `/v1/models` `p50=28.1s`.
   - *Remediation:* Offloaded both to `asyncio.to_thread` with multi-loop-safe `asyncio.Lock` single-flight + bounded TTL caching (`5s` / `10s`), reducing median latency to **`22.66ms` (`/api/health`)** and **`67.21ms` (`/v1/models`)**.
3. **Unprivileged Disk Patching & Agent Workspace Path Gaps (`P1` / Fixed):**
   - *Root Cause:* `POST /api/v1/uix/patches/{patch_id}/apply` (`v4/api/routers/uix.py:116`) only checked `get_current_user` (any tenant user), `UIXAgent.apply_patch` (`v4/agents/uix_agent.py:518`) lacked path containment within `FRONTEND_SRC`, and `_FORBIDDEN_REL_PATHS` (`v4/agents/ergo_agents.py:36`) omitted `.env.*`, `.git/`, and `*.db`/`*.sqlite*`.
   - *Remediation:* Restricted `apply_patch` to `require_admin` + non-production only + `FRONTEND_SRC` realpath jail; broadened `_safe_workspace_path` blocklist and disabled `_tool_run_scoped_tests` in `ENV=production` (`test_security_hardening_part13.py`).
4. **Frontend XSS Hygiene & Navigation Redirect (`P2` / Fixed):**
   - *Root Cause:* `v4/frontend/src/pages/PlatformHome.jsx:96` used `dangerouslySetInnerHTML`; `CommandPalette.jsx:17,259` routed `'Go to Dashboard'`/`G D` to `/` inside `/app` causing an extra redirect hop; `v4/frontend` lacked TypeScript/lint tooling.
   - *Remediation:* Removed `dangerouslySetInnerHTML`, routed `CommandPalette` directly to `/dashboard` with `aria-label` improvements, and added `v4/frontend/tests/static_lint.mjs` (`npm run lint`).

---

## 3. Open-Source MCP & Modernisation Evaluation (Part 7 & Part 11)

- **MCP Servers Audited:**
  - `@playwright/mcp` `0.0.86` (Apache-2.0, `microsoft/playwright-mcp`): verified actively maintained; useful for optional exploratory UI inspection in an isolated browser profile without production credentials, while deterministic `pytest` + Playwright remains primary in CI.
  - `github/github-mcp-server` `v2.3.0` (`2026-11-24`): verified; unnecessary in CI where `gh` CLI + `github.token` least-privilege steps already provide auditable access.
  - `@modelcontextprotocol/server-filesystem` `2.4.2`: not needed at runtime; workspace access stays governed by `ergo_agents.py` `_safe_workspace_path` and host approvals.
- **Stack Versions Audited (`package.json` & `requirements_deploy.txt`):** `react 18.3.1`, `react-router-dom 7.18.7`, `zustand 5.0.13`, `vite 5.4.10` (`dist` builds cleanly; dev-only `esbuild <=0.24.2` / `vite <=6.4.3` advisories do not affect runtime `npm audit --omit=dev`), `fastapi 0.163.2`, `pydantic 2.10.4`, `sqlalchemy 2.0.36`, `alembic 1.14.0`, `celery 5.4.0`, `redis 6.2.0`. No bloated dependencies (`TanStack`, `Radix`, `LiteLLM`) were added prematurely since existing Zustand/Fetch/custom gateway adapters satisfy current public-beta scope cleanly.
