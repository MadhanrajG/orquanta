# ORQUANTA 2.0 — PRODUCTION CUTOVER PLAN (DO NOT EXECUTE WITHOUT APPROVAL)

**Timestamp:** `2026-12-10T07:03Z`  
**Branch / PR:** `fix/auth-ux-render-audit` -> `main` (PR `#6`: https://github.com/MadhanrajG/orquanta/pull/6)

## Pre-Cutover Conditions (All Required Before Step 1)
1. Founder confirms Render account **MFA/2FA enabled** on `orquanta.founder@gmail.com`.
2. Founder chooses Render Plan (**Option A `$0` Free Web + Key Value + Neon** OR **Option B `~$21+/mo` Starter Web + Worker + Beat + billing card**).
3. Founder confirms active DB (`NEON_DATABASE_URL` vs. old PG) and enters/approves production secrets cleanly in Render Environment UI.

## Cutover Sequence
1. **Database Backup & Preflight:** Run `python -m v4.ops.backup` (or `pg_dump`) against active PostgreSQL; confirm single Alembic head `015_user_email_verification` and verify table row counts (`users`, `organizations`, `api_keys`, `jobs`, `metering_ledger`).
2. **Merge PR `#6` -> `main`:** Confirm all 6 PR workflows pass on final head commit; merge via GitHub (`MadhanrajG`). Wait for Cloudflare Pages auto-deploy (`https://orquanta-app.pages.dev`) so `CommandPalette`, `BillingPage`, `DeploymentWizardPage`, `ModelHubPage`, `WebhooksPage`, and Auth UX fixes go live on edge.
3. **Provision New Render Services (`tea-dc9ne6t9el5s73f0c32g`):**
   - Create Key Value (`orquanta-redis`, `singapore`); explicitly set `CELERY_RESULT_BACKEND`.
   - Attach preserved `DATABASE_URL` and security secrets (`JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, `SECRET_KEY`, `CORS_ORIGINS=https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev`, `APP_URL=https://orquanta.com`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, `REQUIRE_DURABLE_QUEUE=true`, `RUN_MIGRATIONS=true`).
   - Provision Docker Web Service (`orquanta`, health `/api/health`) and, if Option B approved, `orquanta-worker` + `orquanta-beat` (`RUN_MIGRATIONS=false`).
4. **Independent New-Origin Verification (`https://<new-service>.onrender.com`):**
   - Confirm `/api/health` (`status: healthy`, `version != 1.0.0`, `database.healthy: true`, `redis.healthy: true`), `/health/readiness`, `/api/v1/pricing/capabilities` (`200`), Celery task test (Option B), and synthetic register/login/logout/revocation.
5. **Cloudflare Worker Cutover (Requires Separate Approval):** Update `BACKEND_URL` in [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9) & [worker.js](file:///c:/ai-gpu-cloud/worker.js) to new `.onrender.com` URL; deploy Worker; replace GitHub Secrets `RENDER_API_KEY` + `RENDER_SERVICE_ID`.
6. **Post-Cutover Smoke & Monitoring:** Verify `https://orquanta.com/`, `/app/login`, `/docs`, `/api/health`, `/metrics`, TLS, CORS headers, and browser console `0` errors. Keep old `orquanta-sg.onrender.com` intact for `<30s` Worker rollback until explicitly retired by founder.
