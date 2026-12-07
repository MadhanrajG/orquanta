# ORQUANTA 2.0 — FOUNDER AND CUSTOMER JOURNEY TEST REPORT

**Date:** 2026-12-08T00:47+05:30 (`2026-12-07T19:17Z`)

---

## 1. Production Founder Account Status (`ORQUANTA_E2E_*`)

- **Credential Discovery (`gh secret list` & Local Environment):** Neither `ORQUANTA_E2E_EMAIL`, `ORQUANTA_E2E_PASSWORD`, `ORQUANTA_E2E_BASE_URL`, `ORQUANTA_E2E_TOTP_SECRET`, nor `ORQUANTA_TEST_TENANT_ID` are present in GitHub Actions Secrets or local environment variables.
- **Compliance with Execution Rules:** Per strict rule (`Do not create a new founder account or reset the existing founder password without approval` and `Never ask for passwords in chat`), authenticated production founder journeys are recorded as **BLOCKED ON EXTERNAL FOUNDER CREDENTIALS** (`ORQUANTA_E2E_*`).

---

## 2. Live Production Unauthenticated / Edge Journeys Verified (`https://orquanta.com/`, `f352423`)

| Journey Step | Target URL / Action | Observed Result | Status |
|---|---|---|---|
| **Public Homepage (`/`)** | `GET https://orquanta.com/` | `200`, title `OrQuanta — The Intelligence Infrastructure for the AI Era`, white background, zero Render branding | **PASS (LIVE)** |
| **Root Shortcut Redirects** | `/login`, `/signin`, `/register`, `/signup`, `/dashboard` | `302` → `/app/login`, `/app/login?mode=register`, `/app/dashboard` | **PASS (LIVE)** |
| **Sign-In UI (`/app/login`)** | Headless Chromium at `1440x900` | Renders OrQuanta logo + `Welcome back`, Google OAuth points to `https://orquanta.com/auth/google/login`, invalid login shows `Invalid email or password.`, `Home` link returns to `/` | **PASS (LIVE)** |
| **CORS Preflight** | `OPTIONS /auth/login` (`orquanta.com`, `www.orquanta.com`, `orquanta-app.pages.dev`) | `204` dynamically echoing each allow-listed `Access-Control-Allow-Origin` + `Vary: Origin` | **PASS (LIVE)** |
| **Authenticated Customer Console (`/api/v1/auth/me`, `/verify-email`, `/pricing/capabilities`)** | Live `orquanta.com` backed by `orquanta-sg` (`v1.0.0`) | Returns `404` because `orquanta-sg` backend cutover is blocked on Render Redis/env setup | **BLOCKED (RENDER CUTOVER)** |

---

## 3. Local Full-Stack Playwright Real-Browser Journeys (`uvicorn` + Built SPA + SQLite)

- **Suite 1 (`v4/tests/test_phase3_browser_customer_journeys.py`):** Public `/`, `/app/` console redirect, CTA targets, `/api/v1/pricing/capabilities`, `/v1/models` category truth, responsive checks at `1440`, `1280`, `1024`, `768`, `390`, `320` px with zero console/page/5xx errors.
- **Suite 2 (`v4/tests/test_browser_journeys_e2e.py`):** Registration, login, session persistence, protected route guard, Dashboard, Goal submission, Job Manager, Live Pricing, Model Hub, AI Playground, Inference API keys, Billing (fail-closed Stripe disclosure), Profile, Audit log, Admin console, and logout across Journeys A–F.
- *(Verified post-final-edit on `6170c72`: local full backend+frontend suite `pytest v4/tests --ignore=v4/tests/test_browser_journeys_e2e.py --ignore=v4/tests/test_phase3_browser_customer_journeys.py -rs` → **`967 passed, 35 skipped, 8 warnings in 773.61s`** [skips strictly external local PG/Redis/Celery/torch]; local Playwright Journeys A–F & public/responsive `pytest v4/tests/test_phase3_browser_customer_journeys.py v4/tests/test_browser_journeys_e2e.py -v` → **`2 passed, 1 warning in 110.11s`**; CI Playwright Run `47905253218` → **`2 passed in 33.57s`** and CI `OrQuanta CI/CD` Browser E2E Run `47905253026` → **`pass (2m35s)`**.)*
