# ORQUANTA 2.0 — DEPLOYMENT RUNBOOK

**Updated:** 2026-12-08T00:47+05:30 (`2026-12-07T19:17Z`)  
**Production Domain:** `https://orquanta.com/` (Cloudflare Worker + Cloudflare Pages `orquanta-app` + Render `orquanta-sg`)

---

## 1. Pre-Deployment Gate Checklist

1. **Confirm `main` CI Status:** All workflows green on PR & `main` (`deploy.yml`, `integration-tests.yml`, `orquanta-ci.yml`, `orquanta-browser-e2e.yml`, plus Alibaba Open Code Review & OpenCode independent audit when secrets configured).
2. **Confirm Protected Files & Zero P0 Blockers:** `v4/alembic/env.py` and `v4/tests/conftest.py` unchanged; zero unresolved P0 code defects; `npm audit --omit=dev --audit-level=high` (`0` vulns) and `pip-audit` passing.
3. **Database Snapshot & Migrations:** Take pre-migration PG snapshot (`python -m v4.ops.backup`) and verify Alembic reaches `015_user_email_verification` (`python -m v4.database.migrate --revision head`).
4. **Verify Render Production Secrets (Never Print Values):** `DATABASE_URL` (PG), `REDIS_URL` (reachable), `JWT_SECRET_KEY`, `API_KEY_SALT`, `AUDIT_HMAC_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `ADMIN_PASSWORD`, `ADMIN_EMAIL`, `CORS_ORIGINS=https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev`, `APP_URL=https://orquanta.com`, `ENV=production`, `DEMO_MODE=false`, `ORQUANTA_DEMO_MODE=false`, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`.

---

## 2. Authorised Deployment Procedure

1. Merge verified PR into `main` via GitHub (never force-push).
2. `OrQuanta CI/CD — $0 Stack` (`.github/workflows/deploy.yml`) automatically runs:
   - `Test Suite`, `Frontend Tests & Build`, `Live PG 16 + Redis 7 + Celery Staging Gate`, `Security Scan`, `Browser E2E (Playwright)`.
   - `Deploy CF Worker + Pages` (`wrangler deploy` for `worker.js` + `wrangler pages deploy dist --project-name orquanta-app`).
   - `Build Docker Image → GHCR` (`ghcr.io/madhanrajg/orquanta`, `amd64` + `arm64`).
   - `Trigger Render Production Deploy` via Render API (`RENDER_API_KEY` + `RENDER_SERVICE_ID`).

---

## 3. Mandatory Post-Deployment Runtime Verification

A trigger `200` is **not** deployment proof. After rollout, verify all of the following against `https://orquanta.com/`:
1. `GET https://orquanta.com/` → `200`, title `OrQuanta — The Intelligence Infrastructure for the AI Era`.
2. `GET https://orquanta.com/login` → `302` → `/app/login`; Playwright loads `Welcome back` with zero console errors or Render branding.
3. `GET https://orquanta.com/api/health` → `200`, `application_healthy: true`, `infrastructure_healthy: true`, `dependencies.database.healthy: true`, `dependencies.redis.healthy: true`.
4. `GET https://orquanta.com/api/v1/pricing/capabilities` → `200` (6 providers present; proves backend is on OrQuanta 2.0, not `v1.0.0`).
5. `GET https://orquanta.com/v1/models` → `200` containing `summary` and category breakdown.
6. Verify authorized test account `/auth/register` → `/auth/login` → `/api/v1/auth/me` (`200`) and `/api/v1/api-keys` create/revoke lifecycle.
