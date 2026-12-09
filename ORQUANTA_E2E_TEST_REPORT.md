# ORQUANTA 2.0 — END-TO-END & AUTOMATED TEST REPORT

**Report Date:** 2026-12-09T08:25+05:30 (`2026-12-09T02:55Z`)  
**Verified Commit:** `3dd7acb` on branch `fix/auth-ux-render-audit` (PR `#6`)

---

## 1. Post-Edit Local Verification Summary

| Suite | Exact Scope & Command | Observed Result | Notes |
|---|---|---|---|
| **Full Backend Regression (Local SQLite)** | `python -m pytest v4/tests --ignore=v4/tests/test_auth_ux_browser.py --ignore=v4/tests/test_browser_journeys_e2e.py --ignore=v4/tests/test_phase3_browser_customer_journeys.py -rs --tb=short` (`1006` collected) | **`971 passed, 35 skipped, 8 warnings`** (`786.18s` / `13m06s`) | All `35` skips require external services (`localhost:5432` PostgreSQL, `localhost:6379` Redis, live distributed/offline specs) and are executed with `0` skips in CI Docker service jobs below. |
| **Complete Playwright Browser E2E** | `python -m pytest v4/tests/test_auth_ux_browser.py v4/tests/test_phase3_browser_customer_journeys.py v4/tests/test_browser_journeys_e2e.py -v --tb=short` | **`3 passed, 1 warning`** (`148.49s` / `2m28s`) | Covers Auth UX (email validation, password visibility toggle, `#auth-confirm-password`, `EMAIL_NOT_VERIFIED`/resend verification, session reload persistence, server-side `/auth/logout` revocation, protected routes, responsive `1440`/`768`/`390`/`320` px) plus Journeys A–F & public routing CTAs against built Vite bundle. |
| **Targeted Auth Lifecycle & Regression** | `test_phase_1_6_7_54_2_regression.py` + `test_auth_lifecycle_hardening.py` | **`118 passed, 3 warnings`** (`74.75s`) | Verifies inactive user blocking (`403`), verification gating, password reset normalization, idempotent verification, and tenant isolation. |
| **Frontend Static Lint, Contracts & Build** | `npm --prefix v4/frontend run lint`, `test`, `build` | Lint `60` files `pass`; **`48 passed, 0 failed`** contracts; `vite build` `9.01s` (`index-Cl8cb4Qu.js 443.88 kB`) | `npm --prefix v4/frontend audit --omit=dev --audit-level=high` reported `0` vulnerabilities. |
| **Python Secret & SAST Scans** | `v4.security.secret_scan` & `v4.ops.security_scan --strict --require bandit --require pip-audit --json` | `0` secrets; `bandit: pass` (`0` HIGH); `pip-audit: pass` | Documented ignore: `PYSEC-2026-2858` on `paramiko 3.5.0`. |

---

## 2. GitHub Actions CI Verification on PR `#6` (`3dd7acb`)

All 6 PR workflows ran cleanly against real Linux containers (PostgreSQL 16 + Redis 7 + Celery Worker/Beat + Playwright):

| Workflow | Run ID | Verified Jobs & Observed Results |
|---|---|---|
| **OrQuanta Core CI** | `48214689658` | `Backend Tests, Security & Migration Gate`: **`29 passed, 1 skipped, 4 warnings in 2.72s`**; `Frontend Lint, Contracts & Build`: **`pass`** (`21s`). |
| **OrQuanta Integration Tests — PostgreSQL 16 + Redis 7** | `48214689733` | `Local Regression (SQLite)` forward & reverse: **`965 passed, 44 skipped, 8 warnings`** (`130.12s` & `103.43s`); `PostgreSQL 16 Integration`: **`14 passed, 1 warning in 2.03s`** (`executed=14 skipped=0`); `Redis 7 + Celery Integration`: **`35 passed, 2 warnings in 0.59s`** (`skipped: []`); `Live Staging Stack (PG 16 + Redis 7 + Celery Worker/Beat)`: **`executed=39 skipped=0`** (`2m30s`); `Frontend Build + npm audit` & `Security — Secrets + Dependency Audit`: **`pass`**. |
| **OrQuanta Browser E2E & Integration** | `48214689857` | `Playwright Customer Journeys & A11y Checks`: **`2 passed, 1 warning in 29.24s`**. |
| **OrQuanta CI/CD — $0 Stack** | `48214689705` | `Test Suite`: **`965 passed, 44 skipped in 122.31s`**; `Live PG 16 + Redis 7 + Celery Staging Gate`: **`pass`** (`2m29s`); `Browser E2E (Playwright)`: **`pass`** (`1m59s`); `Frontend Tests & Build`: **`pass`** (`19s`); `Security Scan`: **`pass`** (`39s`). Deploy jobs correctly skipped on PR. |
| **OpenCode 2.4.5 Read-Only Diagnostics & Audit** | `48214689756` | **`pass`** (`55s`), artifact `opencode-independent-audit-48214689756.zip` uploaded. |
| **Alibaba Open Code Review (v1.14.9)** | `48214689775` | **`pass`** (`16s`), artifact `alibaba-ocr-coverage-48214689775.zip` uploaded. |

---

## 3. Explicit Coverage Boundaries

- **Not Executed Against Live Production Origin:** Because the new founder Render workspace (`tea-dc9ne6t9el5s73f0c32g`) has `0` services provisioned and `https://orquanta.com` currently routes `/api/*` + `/auth/*` to old `orquanta-sg.onrender.com` (`v1.0.0`), end-to-end production browser verification against `https://orquanta.com` using the PR `#6` backend remains **Pending Cutover**.
- **Disabled Beta Cost Controls:** Live RunPod/cloud GPU provisioning (`USE_REAL_PROVIDERS=false`), live LLM inference (`USE_REAL_INFERENCE=false`), live Stripe charges, and real SMTP/OAuth dispatches are intentionally gated/disabled in Public Beta.
