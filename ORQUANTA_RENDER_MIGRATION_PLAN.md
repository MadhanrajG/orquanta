# ORQUANTA — RENDER MIGRATION PLAN

**Date:** 2026-12-08T12:22+05:30 (`2026-12-08T06:52Z`)  
**Source:** Old Render Account (`orquanta-sg.onrender.com`)  
**Target:** New Founder Render Account (`orquanta.founder@gmail.com`, Workspace `tea-dc9ne6t9el5s73f0c32g`, GitHub `MadhanrajG/orquanta`)  
**Current Execution State:** **PAUSED AT STEP 3 GATE (Awaiting Founder Decisions on Security, Plan Tier, Database & Secrets)**

---

## 1. Completed Baseline Steps

- **Account Identity Verified:** `orquanta.founder@gmail.com`, workspace `orquanta.founder's workspace` (`tea-dc9ne6t9el5s73f0c32g`), GitHub `MadhanrajG` connected with access to `MadhanrajG/orquanta`.
- **Workspace Discovery Verified:** Clean empty workspace (`0` services, `0` DBs, `0` Key Value stores, `0` Blueprints).
- **Repo & Old Dependency Audit Completed:** Mapped all references to `orquanta-sg.onrender.com`, `srv-d7oscspj2pic73db5vo0`, old GitHub Secrets (`RENDER_API_KEY`, `RENDER_SERVICE_ID`), and `NEON_DATABASE_URL`.
- **Critical Compatibility Findings Verified in Code:**
  1. [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py#L82) reads **`CORS_ORIGINS`** (not `CORS_ALLOWED_ORIGINS`).
  2. [v4/execution/celery_app.py](file:///c:/ai-gpu-cloud/v4/execution/celery_app.py#L25) computes `REDIS_URL.replace("/0", "/1")` — when Render internal Redis URL omits `/0`, set `CELERY_RESULT_BACKEND` explicitly or allow DB `0` reuse.
  3. [render.yaml](file:///c:/ai-gpu-cloud/render.yaml#L8) requests `plan: starter` ($7/mo) for `orquanta`, `orquanta-worker`, and `orquanta-beat`, which **cannot** run on the current `Hobby` (`No card on file`, `$0`) account without adding a payment method. Render has **no free tier** for background workers (`orquanta-worker` / `orquanta-beat`).

---

## 2. Incremental Execution Plan

### Gate A — Pre-Provisioning Founder Actions & Decisions (Required Before Step 3)
1. **Account Security:** Enable **2FA / MFA** (and set a recovery password) interactively on `orquanta.founder@gmail.com` in Render Account Settings.
2. **Plan Decision (`$0` Free Staging/Beta vs. Paid `Starter` Full Stack):**
   - **Option 1 (`$0` Free Tier, No Card Needed):** Create Free Render Web Service (`orquanta`) + Free Render Key Value (`orquanta-redis`) + connect persistent Neon Postgres (or Render Free Postgres). *Limitation:* Render Free Web Service sleeps after 15m inactivity (Cloudflare cron keeps warm, cold starts ~45s), and Celery background worker/beat cannot run on `$0` Render (async durable GPU job execution stays queued in Redis until a worker runs).
   - **Option 2 (Full Production `render.yaml` Stack, Requires Card):** Add a payment card in Render Billing and approve `Starter` (`$7/mo` each for `orquanta` Web + `orquanta-worker` + `orquanta-beat` = `$21/mo`).
3. **Database & Secrets Decision:**
   - **Data Check:** Clarify whether `orquanta-sg.onrender.com`'s existing database (`NEON_DATABASE_URL` or old PG) holds customer/founder rows to keep, or if fresh provisioning (`alembic upgrade head` `001`–`015`) is approved.
   - **Secret Handling:** Founder pastes existing `DATABASE_URL`, `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY` (or approves generating clean replacement keys for a fresh DB) directly into Render's masked Environment UI.

### Phase B — Provisioning & Backend Validation on New Render Account
1. Create Render **Key Value (Redis)** in `singapore` (`orquanta-redis`) and verify internal connection string (`redis://red-xxx:6379`).
2. Verify PostgreSQL target (`NEON_DATABASE_URL` or `orquanta-db` in `singapore`), take pre-migration backup (`python -m v4.ops.backup` or `pg_dump`), and confirm Alembic head `015_user_email_verification`.
3. Create Render Docker **Web Service** (`orquanta`, repo `MadhanrajG/orquanta`, branch `main`, `singapore`, health check `/api/health`, Dockerfile build args `VITE_API_BASE_URL=https://orquanta.com`, `VITE_WS_BASE_URL=wss://orquanta.com`, `VITE_APP_ENV=production`).
4. *(If Option 2 / Starter approved)* Create `orquanta-worker` and `orquanta-beat` background workers in `singapore` sharing the exact same secrets, `DATABASE_URL`, `REDIS_URL`, and `RUN_MIGRATIONS=false`.
5. Validate the new `.onrender.com` URL **independently before touching `orquanta.com`**:
   - `/api/health` (`application_healthy: true`, `infrastructure_healthy: true`, `database.healthy: true`, `redis.healthy: true`), `/api/v1/pricing/capabilities` (`200`), `/v1/models` (`200`), auth register/login/revocation check, and Celery Redis task dispatch check.

### Phase C — Cloudflare Cutover & Old Account De-Dependency (Separate Approval Required)
1. **Request Founder Approval** before changing `BACKEND_URL` in [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9) / [worker.js](file:///c:/ai-gpu-cloud/worker.js) or updating GitHub Secrets (`RENDER_API_KEY` + `RENDER_SERVICE_ID`).
2. Update [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml), [worker.js](file:///c:/ai-gpu-cloud/worker.js), [.github/workflows/deploy.yml](file:///c:/ai-gpu-cloud/.github/workflows/deploy.yml), [deploy/github_actions/deploy.yml](file:///c:/ai-gpu-cloud/deploy/github_actions/deploy.yml), and `infra/` scripts cleanly via a verified PR to `main`.
3. Re-run CI + E2E smoke tests against `https://orquanta.com/` after rollout.
4. Keep the old Render account services intact as a warm rollback target until founder explicitly authorizes decommissioning.

---

## 3. Rollback Strategy

- **Edge Routing Rollback:** Revert `BACKEND_URL` in [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml) back to `https://orquanta-sg.onrender.com` and run `wrangler deploy` (`< 30s`).
- **Database Rollback:** Preserve pre-migration dump and `alembic -c v4/alembic.ini downgrade` path; never drop or overwrite the old PostgreSQL instance during cutover.
