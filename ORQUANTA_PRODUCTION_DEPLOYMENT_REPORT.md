# ORQUANTA 2.0 — PRODUCTION DEPLOYMENT REPORT

**Date:** 2026-12-07  
**Target Production URL:** `https://orquanta.com/`  
**Main Merge Commit:** `b7d4afa023756665c4d3853742733cf9119a509e` (PR `#3` merged from `uiux/premium-redesign` @ `c42bb33`)  
**Current Release Posture:** **PARTIALLY DEPLOYED — CLOUDFLARE EDGE & REACT SPA LIVE (`b7d4afa`); RENDER BACKEND BLOCKED AT `v1.0.0` ON EXTERNAL ENV/REDIS CONFIG**

---

## 1. Live Production Inspection (Post-Deploy Probes & Playwright Observed)

- **Cloudflare Worker (`/`) & Cloudflare Pages (`/app/*`) — LIVE (`PRODUCTION VERIFIED` @ `b7d4afa`):**
  - `GET https://orquanta.com/` → `HTTP 200` (`13,847` bytes), title `OrQuanta — The Intelligence Infrastructure for the AI Era`, body background `rgb(255, 255, 255)` (white-first OrQuanta 2.0 edge page).
  - `GET https://orquanta.com/app/` & `https://orquanta.com/app/login` → `HTTP 200` (`2,621` bytes), SPA redirects unauthenticated requests to `/app/login` (`Welcome back`), `https://orquanta.com/app/brand/orquanta-logo.png` returns `HTTP 200` (`36,170` bytes), zero browser console or JS errors in headless Chromium.
- **Render Backend Origin (`https://orquanta-sg.onrender.com`, proxied at `/api/*`, `/auth/*`, `/v1/*`, `/docs`) — BLOCKED ON OLD `v1.0.0`:**
  - `Trigger Render Production Deploy` (GitHub job `146826958563`) triggered Render deploy `dep-dcbehn0n74is73bp52d0` for `b7d4afa023756665c4d3853742733cf9119a509e` at `2026-12-07T17:11:56Z`.
  - Subsequent probes against `https://orquanta.com/api/health` and `https://orquanta-sg.onrender.com/health/readiness` still returned `version: "1.0.0"` (`uptime_seconds: 1513.8`, `checks.redis: false`), `/api/v1/pricing/capabilities` → `HTTP 404`, `/auth/verify-email?token=probe` → `HTTP 404`, and `/v1/models` returned the pre-Phase-3 schema (`"is_real": false`).
  - **Root Cause:** `v4/api/main.py` (`require_production_config()`) and `v4/startup_validator.py` now fail closed on startup (`SystemExit`) when `REDIS_URL`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, or production queue/revocation flags are missing/unset in the manually provisioned Render service (`orquanta-sg`), causing Render to keep the prior `v1.0.0` container active.

---

## 2. Git, CI/CD & Release State

- **Merged PR:** PR `#3` (`uiux/premium-redesign` @ `c42bb33` → `main` @ `b7d4afa023756665c4d3853742733cf9119a509e`).
- **Existing RC Branch:** `release/orquanta-2.0-rc1` @ `367c3c1` (preserved untouched).
- **Protected Files:** `v4/alembic/env.py` and `v4/tests/conftest.py` verified clean/unmodified.
- **`main` GitHub Actions Runs (`b7d4afa`):**
  - `47874640222` (`OrQuanta CI/CD — $0 Stack`): **`completed / success`** — `Frontend Tests & Build`, `Test Suite`, `Live PG 16 + Redis 7 + Celery Staging Gate`, `Security Scan`, `Browser E2E (Playwright)`, `Deploy CF Worker + Pages` (`146826958538`), `Build Docker Image → GHCR` (`146826958610`), `Trigger Render Production Deploy` (`146826958563`); `Deploy to Oracle ARM64` skipped (`ORACLE_HOST` unset).
  - `47874640221` (`OrQuanta Integration Tests — PostgreSQL 16 + Redis 7`): **`completed / success`**.
- **Required Owner Action on Render Dashboard (`REQUIRES EXTERNAL ACCESS`):** Provision/attach managed Redis (`REDIS_URL`), set `ORQUANTA_ENCRYPTION_KEY` (valid Fernet key), `AUDIT_HMAC_KEY` (`>= 32` chars), `API_KEY_SALT` (`>= 32` chars), `JWT_SECRET_KEY` (`>= 32` chars), `ADMIN_PASSWORD` (`>= 12` chars), `CORS_ORIGINS=https://orquanta.com,https://orquanta-app.pages.dev`, `APP_URL=https://orquanta.com`, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, `DEMO_MODE=false`, plus optional `SMTP_HOST`/`SENDGRID_API_KEY`, then redeploy Render service `orquanta-sg` (and deploy Celery worker/beat via `render.yaml` Blueprint if running background jobs).

---

## 3. Production Hardening Completed in Deployment Manifests (`IMPLEMENTED` / `LOCALLY VERIFIED`)

- **`render.yaml`:** Added fail-closed `REQUIRE_DURABLE_QUEUE: "true"`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK: "false"`, and `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION: "false"` across `orquanta`, `orquanta-worker`, and `orquanta-beat`.
- **`docker-compose.prod.yml`:** Enforced `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `REQUIRE_DURABLE_QUEUE=true`, and `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`.
- **`.github/workflows/deploy.yml`:** Upgraded `frontend-test` to `npm test` (44 tests), enforced `pip-audit` + `npm audit --omit=dev --audit-level=high` (removing `|| true`), added `test_migration_roundtrip.py` / `test_phase2_hardening.py` / `test_phase3_product_truth.py`, added a Playwright `browser-e2e` job, added a `deploy-render` job using `RENDER_API_KEY` + `RENDER_SERVICE_ID`, and upgraded the `orquanta.com` smoke check to verify `/api/health`, `/`, and `/app/login`.
