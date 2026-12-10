# ORQUANTA 2.0 — LOGIN & AUTHENTICATION ROOT CAUSE ANALYSIS

**Date:** 2026-12-09T07:48+05:30 (`2026-12-09T02:18Z`)  
**Branch:** `fix/auth-ux-render-audit`

---

## 1. Live Production Root Causes (Why Login Breaks on `https://orquanta.com` Today)

1. **Unmigrated Old Render Backend Origin (`https://orquanta-sg.onrender.com`):**
   - **Verified State:** Cloudflare Worker (`wrangler.toml`, `worker.js`) currently proxies `/auth/*` and `/api/*` to the old Render account service `https://orquanta-sg.onrender.com`.
   - **Observed Behavior:** Live probes show `orquanta-sg.onrender.com` runs legacy **`version: "1.0.0"`** with **`redis: false`**, returning **`404 Not Found`** for `/api/v1/auth/me`, `/auth/verify-email`, `/auth/request-verification`, and `/api/v1/pricing/capabilities`. New OrQuanta 2.0 deploys on the old account fail closed in [v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py#L340-L373) (`require_production_config()`) because `REDIS_URL` and production security secrets are missing.
   - **New Founder Render Account (`orquanta.founder@gmail.com` / `tea-dc9ne6t9el5s73f0c32g`):** Verified via browser inspection and Render REST API (`GET /v1/owners`, `/v1/services`) as clean with **`0` resources** (`No card on file`, `2FA Disabled`).
2. **Legacy US Render Service (`https://orquanta.onrender.com`):**
   - **Verified State:** Fails PostgreSQL DNS lookup (`could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`) and has `redis: false`.

---

## 2. Application Authentication Defects Found & Fixed in Repository

| Defect | Exact File & Location | Impact Before Fix | Fix Implemented (`fix/auth-ux-render-audit`) | Status |
|---|---|---|---|---|
| **Missing email syntax validation on registration & login normalization** | [v4/api/models/schemas.py](file:///c:/ai-gpu-cloud/v4/api/models/schemas.py#L19-L48), [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py) | `/auth/register` accepted strings like `"not-an-email"` (`201 Created`); `/auth/login` did not strip/lowercase email or fail fast on empty credentials. | Added regex address validation in `RegisterRequest.normalise_email`, normalization in `LoginRequest.normalise_login_email`, and crisp `422` validation in `POST /auth/login`. | **Implemented & Tested** |
| **Verification bypass on `/auth/register`** | [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py) | Even with `REQUIRE_EMAIL_VERIFICATION=true`, `POST /auth/register` minted and returned an active `access_token` while `email_verified` was `False`. | Withholds `access_token` (`None`) and sets `verification_required: true` when `REQUIRE_EMAIL_VERIFICATION=true`; frontend shows verification notice + resend action instead of failing into `login()`. | **Implemented & Tested** |
| **Disabled users (`is_active=False`) issued JWTs at `/auth/login` and OAuth** | [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py), [v4/api/routers/oauth.py](file:///c:/ai-gpu-cloud/v4/api/routers/oauth.py#L379-L418) | `authenticate_user()` returned disabled users so `/auth/login` issued a token before `get_current_user` later rejected it; `_get_or_create_oauth_user()` omitted `is_active` and `org_id` entirely. | `POST /auth/login` rejects disabled accounts with `403`; OAuth `_get_or_create_oauth_user()` enforces `is_active`, preserves `role`, and includes `org_id` claim; updates `last_login_at` on valid login. | **Implemented & Tested** |
| **Unprotected `/auth/forgot-password` & non-idempotent `/auth/verify-email`** | [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py) | `/auth/forgot-password` lacked `rate_limit_dependency`; `/auth/verify-email` overwrote original `email_verified_at` on repeat clicks. | Added `rate_limit_dependency` to `/auth/forgot-password`; `_apply_email_verification` checks existing verification state and returns `already_verified: true` idempotently. | **Implemented & Tested** |
| **Frontend logout bypassed server-side JWT revocation & raced navigation** | [v4/frontend/src/App.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/App.jsx) | `logout()` cleared `localStorage` locally without calling `POST /auth/logout` (so JWT `jti` stayed unrevoked in Redis); later async `fetch` raced synchronous `window.location.href` redirect. | Converted `logout()` to `async`, awaiting `POST /auth/logout` (`2500ms` timeout, `keepalive: true`) to blacklist the `jti` in Redis before redirecting. | **Implemented & Playwright Tested** |
| **OAuth callback did not hydrate user profile or display errors; cross-origin cookie header missing** | [v4/frontend/src/App.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/App.jsx), [worker.js](file:///c:/ai-gpu-cloud/worker.js#L48-L60) | `oauth/exchange` never hydrated `user`/`orquanta_user` or rendered `?error=...`; Worker omitted `Access-Control-Allow-Credentials: true` needed for `credentials: 'include'` handoff cookies on `www.` / `.pages.dev`. | Decodes JWT claims into `user` + `orquanta_user`, surfaces friendly `?error=` alerts, and emits `Access-Control-Allow-Credentials: true` for allow-listed origins in `worker.js`. | **Implemented & Tested** |

---

## 3. Token Storage & Cookie Security Assessment (`Section 6`)

- **Why Bearer + Short-Lived JWTs + Single-Use `HttpOnly` OAuth Cookies:** All 33 console pages ([v4/frontend/src/api.js](file:///c:/ai-gpu-cloud/v4/frontend/src/api.js)) and OpenAI-compatible SDK endpoints (`/v1/models`, `/v1/chat/completions`) use stateless `Authorization: Bearer` tokens (`get_current_user()`). Adding implicit session-cookie fallback without CSRF double-submit protection was explicitly tested and rejected because stateful cookies caused unauthenticated requests to succeed implicitly without explicit Authorization headers (`200` instead of `401`).
- **Compensating Controls Verified:** Access JWTs carry a strict `15-minute` default expiry (`JWT_ACCESS_EXPIRE_MINUTES=15`), `iss`, `aud`, `jti`, `ver="2"`, client-side `isTokenExpired()` eviction on boot + timer auto-logout, fail-closed Redis `jti` revocation on `/auth/logout`, strict `CSP` (`script-src 'self'`), and zero tokens in URL query parameters (`HttpOnly; SameSite=Strict` cookie-bound `/auth/oauth/exchange`).
- **Note on Customer MFA vs. Render MFA:** OrQuanta customer accounts currently use password (`bcrypt`) / OAuth SSO (`GOOGLE_CLIENT_ID`, `GITHUB_CLIENT_ID`) / OIDC SSO; customer TOTP MFA is **Not Implemented** (distinct from founder Render dashboard MFA).
