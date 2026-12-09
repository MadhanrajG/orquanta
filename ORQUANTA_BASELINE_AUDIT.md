# ORQUANTA 2.0 — PHASE ZERO BASELINE AUDIT

**Audit Date:** 2026-12-08T17:00+05:30 (`2026-12-08T11:30Z`)  
**Repository:** `c:\ai-gpu-cloud` (`https://github.com/MadhanrajG/orquanta`)  
**Baseline Main Commit:** `bb501820d5d586ea68d46b380e262c7dd91a3848` (`Merge PR #5`)  
**Working Branch:** `fix/auth-ux-render-audit` (branched cleanly off `origin/main`)  
**Uncommitted User / Local Files Preserved:** Untracked `ORQUANTA_*.md`, `fix_api_url.ps1` *(if present)*, `validate_*.py`, `benchmark_2b/`, `docs/`

---

## 1. Architecture & Component Inventory

| Layer | Technology & Verified Versions | Authoritative Files | Current State |
|---|---|---|---|
| **Edge Proxy & Marketing** | Cloudflare Worker (`nodejs_compat`, `2024-09-23`) + edge landing HTML | [worker.js](file:///c:/ai-gpu-cloud/worker.js), [landing_page.js](file:///c:/ai-gpu-cloud/landing_page.js), [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml) | **LIVE** on `https://orquanta.com/` (`HTTP 200`, multi-origin CORS, Render interstitial stripping). Points `BACKEND_URL` to old `https://orquanta-sg.onrender.com`. |
| **Frontend SPA** | React `18.3.1`, React Router `7.18.7`, Zustand `5.0.13`, Tailwind `3.4.14`, Vite `5.4.10` (mounted at `/app/`) | [v4/frontend/src/App.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/App.jsx), [v4/frontend/src/api.js](file:///c:/ai-gpu-cloud/v4/frontend/src/api.js), `pages/` (33 pages), `components/` (16 components) | **LIVE** on Cloudflare Pages (`orquanta-app.pages.dev` via `orquanta.com/app/*`). Missing login password toggle, registration password confirmation, resend-verification UI, OAuth user hydration, server-side logout call, and FastAPI 422 array parsing. |
| **Backend API** | Python `3.11`, FastAPI `0.163.2`, Starlette `1.3.1`, Pydantic `2.10.4`, PyJWT `2.15.0`, Uvicorn `0.32.1` | [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py), [v4/api/middleware/auth.py](file:///c:/ai-gpu-cloud/v4/api/middleware/auth.py), [v4/api/routers/oauth.py](file:///c:/ai-gpu-cloud/v4/api/routers/oauth.py), [v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py) | **VERIFIED LOCALLY & IN CI (`bb501820`), NOT LIVE ON RENDER.** Live `orquanta-sg.onrender.com` remains stuck on old `v1.0.0` (`redis: false`). |
| **Database & Migrations** | SQLAlchemy `2.0.36`, Alembic `1.14.0`, `asyncpg 0.30.0`, `psycopg2-binary 2.9.10` (`001`–`015`) | `v4/database/`, `v4/alembic/versions/001`–`015` | Alembic `001`–`015` verified in CI PG16 (`14 passed, 0 skipped`). Production active DB on `orquanta-sg` reports `database: true`, `total_jobs: 0`; `orquanta.onrender.com` fails DNS `dpg-d79bpo14tr6s73cqtit0-a`. |
| **Redis & Workers** | Celery `5.4.0`, Redis client `6.2.0` (`orquanta.jobs`, `orquanta.ops`) | [v4/execution/celery_app.py](file:///c:/ai-gpu-cloud/v4/execution/celery_app.py), [render.yaml](file:///c:/ai-gpu-cloud/render.yaml) | **CI VERIFIED (`35 passed`)**, **NOT DEPLOYED ON RENDER** (`redis: false` on old Render; `0` resources on new Render workspace). |

---

## 2. New Founder Render Account Verification (Read-Only API + Browser Confirmed)

Verified both interactively via browser (`https://dashboard.render.com/`) and read-only Render REST API (`GET /v1/owners`, `/v1/services`, `/v1/postgres`, `/v1/key-value`):
- **Owner Email:** `orquanta.founder@gmail.com` (`tea-dc9ne6t9el5s73f0c32g`, `type: team`, `"orquanta.founder's workspace"`)
- **Services Count:** `0` (`[]`)
- **PostgreSQL Count:** `0` (`[]`)
- **Key Value / Redis Count:** `0` (`[]`)
- **Render Security & Billing Gates:**
  - **2FA / MFA:** `Disabled` on `orquanta.founder@gmail.com` (requires interactive founder setup).
  - **Plan:** `Hobby` (`No card on file`, `$0` monthly spend limit). Paid `Starter` resources (`render.yaml` `orquanta`, `orquanta-worker`, `orquanta-beat`) cannot be created without explicit founder billing approval.

---

## 3. Baseline Test Coverage & Immediate Blockers Identified

- **Baseline CI Coverage (`main` @ `bb501820`):**
  - `OrQuanta CI/CD — $0 Stack` (`47910761416`): `Test Suite`, `Frontend Tests & Build`, `Live PG 16 + Redis 7 + Celery Staging Gate`, `Browser E2E (Playwright)`, `Security Scan` — all `pass`.
  - `OrQuanta Integration Tests` (`47910761460`) & `OrQuanta Core CI` (`47910761401`) — `pass`.
- **Auth & UX Blockers Found in Code Audit (Targeted for Phases 1–3 Fixes):**
  1. Live `orquanta-sg.onrender.com` runs legacy `v1.0.0` (`/api/v1/auth/me`, `/auth/verify-email`, `/api/v1/pricing/capabilities` all `404`), while new `tea-dc9ne6t9el5s73f0c32g` Render account has `0` services.
  2. `RegisterRequest.email` lacks `@`/domain email validation.
  3. `/auth/register` still mints an active `access_token` even when `REQUIRE_EMAIL_VERIFICATION=true`.
  4. `/auth/login` issues a JWT before checking `is_active` on disabled accounts.
  5. `/auth/forgot-password` lacks `rate_limit_dependency`; `/auth/verify-email` overwrites original `email_verified_at` on repeat verification.
  6. OAuth (`v4/api/routers/oauth.py`) omits `org_id` and `is_active` check on login.
  7. Frontend `LoginPage` & auth state lack password visibility toggle, registration password confirmation, client-side validation messages, FastAPI `422` detail-array formatting, OAuth error banner + user profile hydration, `/auth/logout` revocation call, resend-verification UX, and `/reset-password` shortcut route.
