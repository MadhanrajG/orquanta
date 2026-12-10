# ORQUANTA 2.0 — RENDER MIGRATION STATUS

**Date:** 2026-12-09T07:48+05:30 (`2026-12-09T02:18Z`)  
**Scope:** Old Render account audit, new founder Render account verification (`orquanta.founder@gmail.com`), and read-only Render API verification.

---

## 1. Account & Workspace Comparison

| Item | Old Render Account (Preserved for Rollback) | New Founder Render Account (Target Authoritative) | Classification |
|---|---|---|---|
| **Account Email** | Legacy non-founder account | `orquanta.founder@gmail.com` (`usr-dc9ne6t9el5s73f0c38g`) | **Verified** |
| **Workspace** | Legacy workspace | `orquanta.founder's workspace` (`tea-dc9ne6t9el5s73f0c32g`, `type: team`) | **Verified** |
| **GitHub Credential** | Legacy webhook / connection | `MadhanrajG` (`MadhanrajG/orquanta` accessible) | **Verified** |
| **Render API Key (`RENDER_API_KEY`)** | Legacy secret in GitHub Secrets (`2026-04-30`) | **Verified read-only** via `GET /v1/owners`, `/v1/services`, `/v1/postgres`, `/v1/key-value` *(key never logged or committed)* | **Verified** |
| **Render 2FA / MFA** | Unverified | **Disabled** (and no password set) | **Requires Founder Action** |
| **Plan / Billing Status** | Legacy | `Hobby` (`No card on file`, `$0` monthly limit, `0 / 25` services) | **Requires Founder Action** *(if `Starter` workers needed)* |

---

## 2. Live Service & Resource Status

| Resource | Endpoint / ID | Observed State | Status |
|---|---|---|---|
| **New Founder Web Service (`orquanta`)** | None (`Count: 0` via `/v1/services`) | Empty workspace | **Not Provisioned (Awaiting Approval)** |
| **New Founder PostgreSQL (`orquanta-db`)** | None (`Count: 0` via `/v1/postgres`) | Empty workspace | **Not Provisioned (Awaiting Approval)** |
| **New Founder Redis (`orquanta-redis`)** | None (`Count: 0` via `/v1/key-value`) | Empty workspace | **Not Provisioned (Awaiting Approval)** |
| **New Founder Workers (`orquanta-worker`, `orquanta-beat`)** | None | Render background workers require paid `Starter` (`$7/mo` each, no Free tier) | **Blocked (Requires Paid Plan Approval)** |
| **Old Singapore Backend** | `https://orquanta-sg.onrender.com` | **LIVE** (`version: "1.0.0"`, `database: true`, `redis: false`, `total_jobs: 0`, `/api/v1/pricing/capabilities` `404`) | **Verified Active Baseline (Preserved)** |
| **Old Legacy Service ID** | `srv-d7oscspj2pic73db5vo0` ([deploy/github_actions/deploy.yml](file:///c:/ai-gpu-cloud/deploy/github_actions/deploy.yml#L82)) | Legacy hardcoded deploy target | **Verified Obsolete Reference** |
| **Old Broken US Origin** | `https://orquanta.onrender.com` | `degraded` (`could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`, `redis: false`) | **Verified Broken Legacy** |
| **Cloudflare Worker (`orquanta.com`)** | `BACKEND_URL = https://orquanta-sg.onrender.com` ([wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9)) | Live (`200 OK` on `/`, `302` `/login -> /app/login`) | **Deployed (Unchanged until Cutover Approval)** |

---

## 3. Configuration Compatibility Findings for New Render Deployment

1. **CORS Variable Name:** [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py#L82) and [v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py#L362) expect **`CORS_ORIGINS`**, not `CORS_ALLOWED_ORIGINS`.
2. **Celery Result Backend:** [v4/execution/celery_app.py](file:///c:/ai-gpu-cloud/v4/execution/celery_app.py#L25) derives `CELERY_RESULT_BACKEND` via `REDIS_URL.replace("/0", "/1")`. Because Render Key Value internal URLs (`redis://red-xxx:6379`) often lack a `/0` DB suffix (or external TLS uses `rediss://`), `CELERY_RESULT_BACKEND` should be explicitly configured during Render provisioning.
3. **Environment Secrets Required by Fail-Closed Startup ([v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py#L340-L373)):** `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `CORS_ORIGINS` (plus `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY`, `APP_URL`, `ENV=production`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`). None were rotated or generated without approval.
