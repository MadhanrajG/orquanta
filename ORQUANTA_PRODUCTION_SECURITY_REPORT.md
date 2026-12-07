# ORQUANTA 2.0 — PRODUCTION SECURITY REPORT

**Date:** 2026-12-07  
**Branch / HEAD:** `uiux/premium-redesign` @ `83c5d2c` (with Phase 2, Phase 3 & Launch hardening)  
**Compliance Disclaimer:** Engineering-control evidence and automated scans only. Independent external penetration testing and formal SOC 2 Type I/II attestation are **NOT IMPLEMENTED**.

---

## 1. Automated Security Scan Results (Observed Post-Edit)

| Tool / Check | Command Executed | Observed Result | Classification |
|---|---|---|---|
| **Bandit Python SAST (HIGH Severity)** | `bandit -r v4/api v4/agents v4/billing v4/compliance v4/database v4/execution v4/inference v4/monitoring v4/observability v4/ops v4/providers v4/sdk v4/security v4/startup_validator.py -lll -f json` | **`0` HIGH findings** across `51,675` LOC (`0` scan errors; `179` MEDIUM, `146` LOW tracked outside `-lll` high gate) | **LOCALLY VERIFIED** |
| **Python Production Dependency CVE Audit** | `pip-audit -r requirements_deploy.txt --ignore-vuln PYSEC-2026-2858` | **`No known vulnerabilities found, 1 ignored`** (`exit 0`; documented exception `paramiko 3.5.0 - PYSEC-2026-2858`) | **LOCALLY VERIFIED** |
| **Frontend Runtime Dependency CVE Audit** | `npm --prefix v4/frontend audit --omit=dev --audit-level=high` | **`found 0 vulnerabilities`** (`exit 0`). Unscoped devDependencies report `esbuild <=0.24.2` (moderate) + `vite <=6.4.3` (high dev-server advisory `GHSA-67mh-4wv8-2f99`). | **LOCALLY VERIFIED** |
| **Tracked Secret Scan** | `python -m v4.security.secret_scan` | `No hard-coded secrets found in tracked files.` (`exit 0`) | **LOCALLY VERIFIED** |
| **SOC 2 Structural Controls** | `python -m v4.compliance.soc2 --json` | `9/12` structural controls PASS in keyless dev shell; `CC6.1`, `CC6.8`, `PI1.1` fail closed (`not_implemented`) when `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, and `AUDIT_HMAC_KEY` are absent | **LOCALLY VERIFIED** |
| **External Penetration Test & Container Image Scan** | External offensive assessment / GHCR Trivy | Not executed in workstation environment | **NOT IMPLEMENTED** / **REQUIRES EXTERNAL ACCESS** |

---

## 2. Control & Tenant Isolation Verification

- **Tenant Isolation & RBAC:** Enforced across `goals`, `jobs`, `deployment_wizard`, `inference` (`deployments` + `deployment_store`), `usage` (`/ledger` + `/reconciliation`), `audit`, `api_keys`, `byok`, `trust_centre`, and `ws` job event streams (`test_security_remediation.py`, `test_phase2_hardening.py`).
- **API Keys & BYOK:** API keys (`sk-orq-...`) stored as SHA-256 hashes only; BYOK credentials encrypted via Fernet (`ORQUANTA_ENCRYPTION_KEY`, fail-closed if unset). Normalized provider errors strip API keys (`test_no_api_keys_in_normalized_errors`).
- **Authentication, JWT Revocation & Rate Limits:** Password reset and email verification (`015_user_email_verification`, `POST /auth/request-verification`, `POST/GET /auth/verify-email`, optional `REQUIRE_EMAIL_VERIFICATION=true` gate) support `SMTP_HOST` & `SENDGRID_API_KEY`; Redis JWT blacklist fails closed in strict outage windows (`ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false` required in production/Render/Docker Compose); login rate limiting and route rate dependencies (`api_keys.py`, `goals.py`, `jobs.py`, `/auth/request-verification`) enforced.
- **Edge Security Headers & CORS:** `SecurityHeadersMiddleware` emits strict route-scoped `Content-Security-Policy`, `Strict-Transport-Security`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy`. Production CORS forbids wildcard `*`.
- **Fail-Closed Runtime Manifests:** `render.yaml`, `docker-compose.prod.yml`, `startup_validator.py`, and `durable_pipeline.py` enforce PostgreSQL, Redis revocation, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, and `DEMO_MODE=false`.
