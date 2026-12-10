# ORQUANTA 2.0 — RENDER DEPLOYMENT EXECUTION PLAN

**Timestamp:** `2026-12-09T07:18Z` (`2026-12-09T12:48+05:30`)

## 1. Pre-Provisioning Gate (Founder Approval Required)
1. **Plan Decision:** Approve **Option A (`$0` Free Web + Key Value + Neon)** OR **Option B (`Starter` `$21/mo` Web + Worker + Beat + billing card)**.
2. **Database & Secret Preservation:** Confirm active `DATABASE_URL` / `NEON_DATABASE_URL` used by `orquanta-sg.onrender.com`, execute `v4.ops.backup`, and confirm whether existing secrets (`JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY`) are transferred or cleanly regenerated.
3. **API Key Scope (When Ready for CI Deploy):** Existing `RENDER_API_KEY` is READ-ONLY; keep read-only until you choose to provision CI deploy keys into GitHub Secrets.

## 2. Safe Provisioning Sequence (Zero Impact on Old Production)
1. **Create Redis:** Provision Key Value (`orquanta-redis`, `singapore`) in workspace `tea-dc9ne6t9el5s73f0c32g`; copy internal `REDIS_URL` and set `CELERY_RESULT_BACKEND` explicitly (appending `/0` or matching URL).
2. **Connect PostgreSQL:** Verify Neon snapshot/backup, run `alembic upgrade head` (or let web boot run `RUN_MIGRATIONS=true`), verify `alembic_version = 015_user_email_verification`.
3. **Deploy Web Service (`orquanta`):** Docker ([Dockerfile](file:///c:/ai-gpu-cloud/Dockerfile)), repo `MadhanrajG/orquanta`, branch `main` (post PR `#6` merge), region `singapore`, health path `/api/health`. Required non-secret vars:
   - `ENV=production`, `APP_URL=https://orquanta.com`
   - `CORS_ORIGINS=https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev`
   - `DEMO_MODE=false`, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, `RUN_MIGRATIONS=true`.
4. **Deploy Workers (Option B Only):** Provision `orquanta-worker` and `orquanta-beat` ([render.yaml](file:///c:/ai-gpu-cloud/render.yaml)) with `RUN_MIGRATIONS=false` and identical `DATABASE_URL`, `REDIS_URL`, `CELERY_RESULT_BACKEND`, and security secrets.
5. **Independent Staging Validation:** Verify new `https://<new-service>.onrender.com/api/health`, `/health/readiness`, `/api/v1/pricing/capabilities`, and synthetic login/logout **before** changing [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml).
