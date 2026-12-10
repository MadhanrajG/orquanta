# ORQUANTA 2.0 — RENDER FINAL ARCHITECTURE

**Timestamp:** `2026-12-09T07:18Z` (`2026-12-09T12:48+05:30`)  
**Target Workspace:** `orquanta.founder@gmail.com` / `orquanta.founder's workspace` (`tea-dc9ne6t9el5s73f0c32g`)

## 1. Verified Workspace & Access Boundaries
- **Workspace & Repo:** `tea-dc9ne6t9el5s73f0c32g` (`Hobby`, `No card on file`), GitHub credential `MadhanrajG` (`MadhanrajG/orquanta`).
- **Inventory & Security State:** `0` web services, `0` background workers, `0` PostgreSQL DBs, `0` Key Value stores, `0` Blueprints. Founder reports Render MFA is now **ENABLED** (local browser subagent could not re-verify live UI due to subagent `429` quota limit; `RENDER_API_KEY` is strictly **READ-ONLY**).

## 2. Target Services & Verified Environment Variables
| Component | Authoritative Runtime / File | Key Config Requirements Verified in Code |
|---|---|---|
| **A. API Web Service (`orquanta`)** | [Dockerfile](file:///c:/ai-gpu-cloud/Dockerfile), `singapore`, health `/api/health` | Must set **`CORS_ORIGINS`** ([v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py#L82), **not** `CORS_ALLOWED_ORIGINS`), `APP_URL=https://orquanta.com`, `ENV=production`, `RUN_MIGRATIONS=true`, `REQUIRE_DURABLE_QUEUE=true`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`. |
| **B. Celery Worker (`orquanta-worker`)** | `celery -A v4.execution.celery_app worker --loglevel=info --concurrency=2 -Q orquanta.jobs,orquanta.ops` | Requires `RUN_MIGRATIONS=false`, shared `DATABASE_URL` + `REDIS_URL` + security secrets. No `$0` Render tier exists. |
| **C. Celery Beat (`orquanta-beat`)** | `celery -A v4.execution.celery_app beat --loglevel=info` | Single-instance scheduler for 60s reconciler & 2m provider health checks (`orquanta.ops`). No `$0` Render tier exists. |
| **D. PostgreSQL** | Persistent Neon (`NEON_DATABASE_URL`) or Render Managed PG 16 | Fail-closed validator forbids SQLite in `ENV=production` ([v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py)). |
| **E. Redis / Key Value** | Render Key Value (`singapore`, `redis://red-xxx:6379`) | [v4/execution/celery_app.py](file:///c:/ai-gpu-cloud/v4/execution/celery_app.py#L25) derives `CELERY_RESULT_BACKEND` via `REDIS_URL.replace("/0", "/1")` — **must set `CELERY_RESULT_BACKEND` explicitly** when Render internal Redis URL omits `/0`. |
| **F. Frontend Edge & SPA** | [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml), [worker.js](file:///c:/ai-gpu-cloud/worker.js), Cloudflare Pages | Keep `BACKEND_URL = "https://orquanta-sg.onrender.com"` untouched until new `.onrender.com` origin passes staging checks and founder approves cutover. |

## 3. Required Secret Names (Enter Only in Render Environment UI)
`DATABASE_URL`, `REDIS_URL`, `CELERY_RESULT_BACKEND`, `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY`, `CORS_ORIGINS`, `APP_URL` (+ optional `SMTP_*` / `SENDGRID_API_KEY`, `GOOGLE_CLIENT_ID`/`SECRET`, `GITHUB_CLIENT_ID`/`SECRET`).
