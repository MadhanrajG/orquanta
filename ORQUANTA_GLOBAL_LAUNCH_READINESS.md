# ORQUANTA 2.0 — GLOBAL PRODUCTION LAUNCH READINESS

**Assessment Date:** 2026-12-09T08:25+05:30 (`2026-12-09T02:55Z`)  
**Candidate Release:** `fix/auth-ux-render-audit` (`3dd7acb`, PR `#6` open against `main` @ `bb501820`)  
**Overall Verdict:** **CODE & CI LAUNCH-READY FOR PUBLIC BETA; LIVE CUTOVER HELD ON FOUNDER INFRASTRUCTURE APPROVALS**

---

## 1. Readiness Scorecard Across Domains

| Domain | Status | Evidence & Remaining Gate |
|---|---|---|
| **1. Public Site & React SPA (`/`, `/app/*`)** | **Verified & Ready (`PR #6`)** | `48/48` frontend contracts, `60`-file static XSS lint, Vite production bundle (`index-Cl8cb4Qu.js`), and all `3` Playwright suites (`test_auth_ux_browser.py`, `test_phase3_browser_customer_journeys.py`, `test_browser_journeys_e2e.py`) pass across `1440`/`768`/`390`/`320` px. Global live SPA still awaits PR `#6` merge to `main`. |
| **2. Authentication Lifecycle & Session Safety** | **Implemented & Tested (`PR #6`)** | Email regex validation, `REQUIRE_EMAIL_VERIFICATION` withholding of registration JWTs, `is_active` blocking (`403`) across password + OAuth login, `/auth/forgot-password` rate limiting + anti-enumeration, idempotent `/auth/verify-email`, Redis `jti` revocation awaited on logout, FastAPI `422` detail parser (`extractApiError`), and `/resend-verification` + `/reset-password` routes all pass backend + Playwright suites. Customer TOTP MFA is **Not Implemented**. |
| **3. PostgreSQL 16 + Alembic Schema (`001`–`015`)** | **CI Verified** | PostgreSQL 16 CI (`14 passed, 0 skipped`) + Live Staging Stack (`39 executed, 0 skipped`). Fail-closed startup blocks SQLite in `ENV=production`. Live target DB decision (`NEON_DATABASE_URL` reuse vs. fresh Render PG) awaits founder confirmation. |
| **4. Redis 7 & Celery Durable Queueing** | **CI Verified** | Redis 7 + Celery Worker/Beat CI (`35 passed, 0 skipped`). Production deployment on Render requires either a Free Key Value Web-only setup OR `Starter` plan billing approval (`$7/mo` each for `orquanta-worker` + `orquanta-beat`, plus explicit `CELERY_RESULT_BACKEND`). |
| **5. Security, Governance & Independent Reviews** | **Verified & Passed** | `secret_scan` (`0` secrets), `bandit -lll` (`0` HIGH), `pip-audit` (`pass`, ignored `PYSEC-2026-2858`), `npm audit --omit=dev` (`0` CVEs), `OpenCode 2.4.5` (`pass`), and `Alibaba Open Code Review v1.14.9` (`pass`). External pen test and container Trivy scan are **Not Implemented**. |
| **6. Public Beta Commercial & Cost Controls** | **Enforced Safe** | `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, Stripe fail-closed `503`. Zero paid workloads can trigger accidentally. Documented in [docs/ORQUANTA_PUBLIC_BETA_POLICIES.md](file:///c:/ai-gpu-cloud/docs/ORQUANTA_PUBLIC_BETA_POLICIES.md). |
| **7. Authoritative New Founder Render Workspace** | **Audited / Blocked on Approvals** | `orquanta.founder@gmail.com` (`tea-dc9ne6t9el5s73f0c32g`, GitHub `MadhanrajG`) verified read-only via browser & Render REST API: `0` services, `0` DBs, `0` Redis stores, `Hobby` (`No card on file`), **`2FA Disabled`**. Old `orquanta-sg.onrender.com` remains untouched on `v1.0.0` as live rollback baseline. |

---

## 2. Strict Action Sequencing to Go Live on `https://orquanta.com`

1. **Founder Security Step (Before Any Secret Storage):** Enable **2FA/MFA** interactively on `orquanta.founder@gmail.com` in Render Account Settings.
2. **Founder Infrastructure & Data Decision:**
   - Choose **`$0` Free Web + Key Value + Neon PG** (web-only, sleeps after 15m, no Celery worker tier) **OR** approve adding billing card + **`Starter` (`$21/mo` across Web + Worker + Beat)**.
   - Confirm whether `orquanta-sg.onrender.com` uses `NEON_DATABASE_URL` and populate `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY`, `CORS_ORIGINS`, `DATABASE_URL`, `REDIS_URL`, and `CELERY_RESULT_BACKEND` (plus optional SMTP/SendGrid & OAuth client credentials).
3. **Merge PR `#6` -> `main` & Deploy to New Render Workspace:** Provision & verify `/api/health`, `/health/readiness` (`database: true`, `redis: true`), `/api/v1/pricing/capabilities` (`200`), and register/login/logout on the new `.onrender.com` origin **before** modifying Cloudflare routing.
4. **Controlled Cloudflare Cutover:** Update `BACKEND_URL` in [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9) / [worker.js](file:///c:/ai-gpu-cloud/worker.js) and replace GitHub Secrets `RENDER_API_KEY` + `RENDER_SERVICE_ID` with the new founder workspace values. Preserve old `orquanta-sg.onrender.com` untouched until full post-cutover E2E on `https://orquanta.com/` succeeds.
