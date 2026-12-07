# ORQUANTA 2.0 — BACKEND CUTOVER AUDIT

**Date:** 2026-12-08T00:46+05:30 (`2026-12-07T19:16Z`)  
**Target Domain:** `https://orquanta.com/` → Cloudflare Worker (`worker.js` + `wrangler.toml`) → Render Origin (`BACKEND_URL`)

---

## 1. Exact Runtime State of All Production Origins

| Origin / Service | Deployed Version / Schema | Database & Redis Readiness | Primary Root Cause / Status |
|---|---|---|---|
| **`https://orquanta.com/`** (Cloudflare Worker) | `main` @ `f352423` (`deploy.yml` run `47890079472`) | N/A (Edge CDN/Worker) | **LIVE.** Serves white-first OrQuanta 2.0 edge page (`200`), redirects `/login`, `/signin`, `/register`, `/signup`, `/dashboard` (`302`), strips Render cold-start HTML, and enforces multi-origin CORS (`Vary: Origin`). |
| **`https://orquanta-app.pages.dev` & `orquanta.com/app/*`** (Cloudflare Pages) | `main` @ `f352423` | N/A (Static SPA) | **LIVE.** Serves `index-THFwFogg.js` (`orquanta.com` `VITE_API_BASE_URL`), `Welcome back` login UI, `30s` auth timeout, `${API}` OAuth URLs, zero console errors on initial load. |
| **`https://orquanta-sg.onrender.com`** (`BACKEND_URL` target) | **Old `v1.0.0`** (`uptime_seconds: 5242.0` at `18:34:46Z`) | `database: true`, **`redis: false`** | **STUCK ON `v1.0.0` (BLOCKED).** `/auth/login` (`401`), `/api/v1/billing/plans` (`200`), `/v1/models` (`200` v1 schema) work, **but `/api/v1/auth/me`, `/api/v1/pricing/capabilities`, and `/auth/verify-email` return `404`**. New OrQuanta 2.0 deploys fail closed in `v4/api/main.py:118-126` (`require_production_config()`) because Render lacks `REDIS_URL` and required secrets. |
| **`https://orquanta.onrender.com`** (Legacy US Render service) | Intermediate broken build | `database: false` (`could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`), `redis: false`, `demo_mode: true` | **BROKEN LEGACY SERVICE.** Frontend route `/app/login` crashes in ErrorBoundary (`ReferenceError: Crown is not defined`). Must be retired/redirected or re-provisioned cleanly. |

---

## 2. Exact `require_production_config()` & `validate_env()` Checklist (`v4/startup_validator.py`)

Verified directly from `v4/startup_validator.py` lines 76–118, 246–284, and 340–373:

| Variable | Required Condition in `ENV=production` | Observed on `orquanta-sg` |
|---|---|---|
| `DATABASE_URL` | Must start with `postgresql://`, `postgres://`, or `postgresql+` (SQLite forbidden) | `true` (via `/health/readiness`) |
| `REDIS_URL` | Must be set & reachable (JWT blacklist + Celery fail closed without Redis) | **FALSE (`redis: false`) — BLOCKER** |
| `JWT_SECRET_KEY` | ≥ 32 chars, not in `WEAK_SECRETS` | `true` (via `/health/readiness`) |
| `API_KEY_SALT` | ≥ 32 chars, not in `WEAK_SECRETS` | Unverified externally (must confirm in Render) |
| `AUDIT_HMAC_KEY` | ≥ 32 chars, not in `WEAK_SECRETS` | Unverified externally (must confirm in Render) |
| `ORQUANTA_ENCRYPTION_KEY` | Valid 44-char URL-safe base64 Fernet key (32 decoded bytes) | Unverified externally (likely missing — BLOCKER) |
| `ADMIN_PASSWORD` | ≥ 12 chars, not in `WEAK_SECRETS` | Unverified externally |
| `ADMIN_EMAIL` | Set (`admin@orquanta.com` / `admin@orquanta.ai`) | Unverified externally |
| `CORS_ORIGINS` | Explicit allow-list, must NOT contain `*` | Must include `https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev` |
| `APP_URL` | `https://orquanta.com` (never localhost) | Must verify in Render |
| `REQUIRE_DURABLE_QUEUE` | `true` (must not be `false`) | Set in `render.yaml` |
| `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK` | `false` | Set in `render.yaml` |
| `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION` | `false` | Set in `render.yaml` |
| `DEMO_MODE` & `ORQUANTA_DEMO_MODE` | `false` | Must verify `false` on Render |
| `USE_REAL_PROVIDERS` / `USE_REAL_INFERENCE` | `false` / `false` (Public Beta safety default) | Verified safe beta defaults |

---

## 3. Exact External Actions Required by Founder to Complete Backend Cutover

1. Open **Render Dashboard** for `orquanta-sg` (Singapore) and attach a reachable managed Redis instance (`REDIS_URL`).
2. Verify/set `ORQUANTA_ENCRYPTION_KEY` (generate via `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`), `AUDIT_HMAC_KEY` (≥32 random chars), `API_KEY_SALT` (≥32 random chars), `JWT_SECRET_KEY` (≥32 random chars), `ADMIN_PASSWORD` (≥12 random chars), `APP_URL=https://orquanta.com`, `CORS_ORIGINS=https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev`, `DEMO_MODE=false`, `ORQUANTA_DEMO_MODE=false`, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`.
3. Confirm `RENDER_SERVICE_ID` in GitHub Secrets matches **`orquanta-sg`** (not the broken `orquanta` US service!) and redeploy `orquanta-sg`, plus deploy `orquanta-worker` and `orquanta-beat` from `render.yaml` (`plan: starter` recommended so free-tier 15-min sleep never triggers).
4. Retire or fix `orquanta.onrender.com` (broken `dpg-d79bpo14tr6s73cqtit0-a` DB + stale UI).
5. Verify post-cutover: `GET https://orquanta.com/api/health` returns `application_healthy: true`, `infrastructure_healthy: true`, `dependencies.redis.healthy: true`, and `GET https://orquanta.com/api/v1/pricing/capabilities` returns `200`.
