# ORQUANTA 2.0 — SECURITY AND GOVERNANCE AUDIT

**Date:** 2026-12-08T00:46+05:30 (`2026-12-07T19:16Z`)  
**Scope:** OWASP Top 10, Auth/JWT/RBAC, Tenant Isolation, Agent Sandboxing, SSRF, Secrets, Dependencies, Supply Chain, Governance.

---

## 1. Automated Security Verification (Post-Edit Observed)

| Control / Tool | Command Executed | Observed Result |
|---|---|---|
| **Secret Scan** | `python -m v4.security.secret_scan` | `No hard-coded secrets found in tracked files.` (`exit 0`) |
| **Bandit Python SAST (`-lll`)** | `python -m v4.ops.security_scan --strict --require bandit --require pip-audit --json` | `bandit`: `status: pass`, `exit: 0` (`0` HIGH findings) |
| **Python Dependency Audit** | `pip-audit -r requirements_deploy.txt --ignore-vuln PYSEC-2026-2858` | `status: pass`, `exit: 0` (1 documented exception: `paramiko 3.5.0` / `PYSEC-2026-2858`) |
| **Frontend Runtime Audit** | `npm --prefix v4/frontend audit --omit=dev --audit-level=high` | `status: pass`, `exit: 0` (`0` prod runtime CVEs; dev-only `vite`/`esbuild` advisories tracked) |
| **Frontend Static XSS Lint** | `npm --prefix v4/frontend run lint` (`tests/static_lint.mjs`) | Passed across all `60` frontend source files (`0` `dangerouslySetInnerHTML`/`eval`/`innerHTML`/`document.write`) |

---

## 2. Security Controls Audited & Hardened

- **Authentication, JWT & Revocation (`v4/api/middleware/auth.py`):** HS256 JWT validation enforces `sub` + `version`, queries active user context in DB, checks Redis revocation (`_get_redis_blacklist()`), and fails closed in production (`ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false` enforced in `render.yaml`, `docker-compose.prod.yml`, `startup_validator.py`). Rate limiting enforced on login (per-account + trusted-proxy-aware IP) and sensitive routers (`goals.py`, `jobs.py`, `api_keys.py`, `/auth/request-verification`).
- **Tenant Isolation & RBAC:** Enforced across `goals`, `jobs`, `deployments`, `usage` (`/ledger` + `/reconciliation`), `byok`, `webhooks`, `schedules`, `api_keys`, `audit`, `admin`, and now `uix.py` (`POST /api/v1/uix/patches/{patch_id}/apply` upgraded from `get_current_user` to `require_admin` + blocked in `ENV=production` / `staging`).
- **Agent Sandbox & Tool Execution (`v4/agents/ergo_agents.py`, `uix_agent.py`, `ergo_agent_runtime.py`):**
  - `_safe_workspace_path()` now blocks `.env*`, `.git/`, `*.db`, `*.sqlite`, `*.sqlite3`, `*.secret`, `.pem`/`.key`/`.pfx`/`.p12`, `v4/alembic/env.py`, and `v4/tests/conftest.py`, plus realpath symlink escape prevention.
  - `_tool_run_scoped_tests()` fails closed when `ENV=production` / `prod`.
  - `UIXAgent.apply_patch()` enforces strict `FRONTEND_SRC.resolve()` path containment and blocks disk writes in `production`/`staging`.
  - **Residual Risk (P3):** `v4/agents/tool_registry.py:443` `_send_slack()` uses `os.getenv("SLACK_WEBHOOK_URL")` via `urllib.request.urlopen` directly; because the URL comes solely from server env (not tenant input), SSRF exposure is low, though migrating to `safe_http.safe_request` is recommended.
- **SSRF & Outbound Webhooks (`v4/security/safe_http.py`, `v4/api/routers/webhooks.py`):** User webhook registration validates public IP resolution via `resolve_public()`, and deliveries route through `safe_request()` (IP-pinned, non-redirect-following, blocking RFC1918/link-local/NAT64/IPv6-mapped addresses).
- **BYOK & API Keys:** API keys stored as SHA-256 hashes only (`sk-orq-...` prefix + read/write/admin scope checks); BYOK provider keys encrypted via Fernet (`ORQUANTA_ENCRYPTION_KEY`, fail closed when missing or invalid).
- **Edge Security Headers & CORS (`worker.js`, `v4/api/main.py`):** Emits HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, strict route CSP, multi-origin `Access-Control-Allow-Origin` allow-list (`orquanta.com`, `www.orquanta.com`, `orquanta-app.pages.dev`) with `Vary: Origin`, and strips Render cold-start HTML interstitials on edge API responses.
- **Unverified / Not Implemented External Controls:** Container vulnerability scan (Trivy on GHCR image), formal external penetration test, and third-party SOC 2 Type I/II audit remain **NOT IMPLEMENTED**.
