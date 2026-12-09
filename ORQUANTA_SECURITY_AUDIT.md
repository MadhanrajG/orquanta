# ORQUANTA 2.0 — SECURITY AUDIT REPORT

**Audit Date:** 2026-12-09T07:50+05:30 (`2026-12-09T02:20Z`)  
**Branch:** `fix/auth-ux-render-audit`

---

## 1. Automated Security Verification (Post-Final-Edit Observed)

| Check / Tool | Exact Command | Observed Result | Classification |
|---|---|---|---|
| **Secret Scan** | `python -m v4.security.secret_scan` | `No hard-coded secrets found in tracked files.` (`exit 0`) | **Verified & Passed** |
| **Bandit SAST (`-lll`)** | `python -m v4.ops.security_scan --strict --require bandit --require pip-audit --json` | `bandit: pass` (`exit: 0`, `0` HIGH findings) | **Verified & Passed** |
| **Python Dependency Audit** | `pip-audit -r requirements_deploy.txt` | `pip-audit: pass` (`exit: 0`, documented ignore: `PYSEC-2026-2858` on `paramiko 3.5.0`) | **Verified & Passed** |
| **Frontend Runtime Audit** | `npm --prefix v4/frontend audit --omit=dev --audit-level=high` | `found 0 vulnerabilities` (`exit 0`) | **Verified & Passed** |
| **Frontend XSS Static Lint** | `npm --prefix v4/frontend run lint` | `Static lint passed across 60 frontend source files.` | **Verified & Passed** |

---

## 2. Security Controls Hardened & Audited

- **Authentication & Account Boundaries (`v4/api/main.py`, `auth.py`, `schemas.py`, `oauth.py`):**
  - Enforced email format regex on `RegisterRequest`, normalized `LoginRequest` emails, rejected inactive (`is_active=False`) accounts with `403` at `/auth/login` and in OAuth callbacks, withheld `access_token` at `/auth/register` when `REQUIRE_EMAIL_VERIFICATION=true`, added `rate_limit_dependency` to `/auth/forgot-password`, and ensured `/auth/logout` revokes `jti` server-side before frontend redirect.
  - Preserved strict Bearer auth (`get_current_user`) after confirming implicit cookie fallback without CSRF tokens breaks stateless API boundaries (`200` on unauthenticated calls). OAuth handoff uses short-lived (`60s`) `HttpOnly; SameSite=Strict` cookies bound to a single-use code.
- **Tenant Isolation & RBAC:** Organization ownership enforced across jobs, deployments, goals, BYOK credentials, RAG documents, API keys, webhooks, schedules, usage ledger, and admin endpoints; `POST /api/v1/uix/patches/{id}/apply` restricted to `require_admin` + non-production only.
- **Agent Sandboxing & SSRF:** `_safe_workspace_path()` blocks `.env*`, `.git/`, `*.db`, `*.sqlite*`, `.secret`, `.pem`/`.key`; `_tool_run_scoped_tests()` blocked in `ENV=production`; `safe_request()` + `resolve_public()` block private/RFC1918/metadata IPs on outbound webhooks.
- **Safety Flags Preserved:** `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false` (prod/staging), `REQUIRE_DURABLE_QUEUE=true`, fail-closed Stripe billing.

---

## 3. Residual Security Risks & Unverified Items

1. **Render Founder Account 2FA Disabled (`P1`):** `orquanta.founder@gmail.com` currently has `2FA: Disabled` in Render Dashboard — must be enabled interactively by the founder.
2. **Legacy Render GitHub Secrets (`P1`):** `RENDER_API_KEY` and `RENDER_SERVICE_ID` in GitHub Actions still point to the old Render account until cutover is approved.
3. **Runtime Secret Management Note:** A new founder `RENDER_API_KEY` was supplied interactively during this session; it was used solely in memory for read-only verification (`GET /v1/owners`, `/v1/services`, `/v1/postgres`, `/v1/key-value`) and was **not** written to any file, commit, or log. The founder should store it only in GitHub Actions Secrets when ready for cutover (or rotate it post-cutover if desired).
4. **Dev-Only Vite/esbuild Advisories (`P3`):** `npm audit --omit=dev` has `0` CVEs; dev build chain advisories (`vite 5.4.10` / `esbuild <=0.24.2`) remain queued for next major build-tool upgrade.
5. **External Verification Not Executed:** Container Trivy scan, formal third-party penetration test, and external SOC 2 Type I/II audit remain **Not Implemented**.
