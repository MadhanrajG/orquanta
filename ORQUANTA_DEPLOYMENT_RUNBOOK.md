# ORQUANTA DEPLOYMENT RUNBOOK (Deploy · Backup · Restore · Rollback)

**Authoritative operational procedure.** Stack: FastAPI on Render · Cloudflare Worker (edge/landing)
+ Cloudflare Pages (React SPA at `/app/`) · PostgreSQL 16 · Redis 7 · Celery worker+beat.

> Status labels: `VERIFIED` (run here) · `PROCEDURE` (documented, not yet executed) · `EXTERNAL` (owner/console action).

---

## 0. Architecture & routing contract (verified 2026-12-05)

- `orquanta.com/` → Worker landing page (edge HTML).
- `orquanta.com/app/*` → Worker **strips `/app`** → Cloudflare Pages SPA. Vite `base:'/app/'`,
  `BrowserRouter basename` from `BASE_URL`, Pages `_redirects` = `/* /index.html 200`.
- `orquanta.com/api/*`, `/auth/*`, `/v1/*`, `/ws/*`, `/health`, `/docs` → Worker → Render backend.
- Backend can also serve the SPA (`/assets` + `/app/assets`) for direct-hosting fallback.

---

## 1. Pre-deploy gates (all must be green) — `EXTERNAL`

1. `integration-tests.yml` green on the release branch (6 jobs incl. live PG16/Redis7/Celery).
2. Local suite green: `pytest v4/tests` → 0 failed.
3. `cd v4/frontend && npm ci && npm run build` succeeds; `npm audit --omit=dev --audit-level=high` clean.
4. Secret scan clean: `python -m v4.security.secret_scan .`
5. Required env set in Render (never in frontend build): `JWT_SECRET_KEY`, `AUDIT_HMAC_KEY`,
   `API_KEY_SALT`, `ORQUANTA_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `CORS_ORIGINS`,
   `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, provider keys.

## 2. Database migration — `PROCEDURE`

```bash
# Point alembic.ini sqlalchemy.url at the target DB (sync psycopg2 driver), then:
alembic -c alembic.ini upgrade head        # forward-only; never edit applied migrations
alembic -c alembic.ini current             # confirm head = 010_billing_notebooks
```
Take a pre-migration backup (§3) first. Migrations are forward-only; create new revisions for changes.

## 3. Backup — `PROCEDURE`

```bash
# PostgreSQL (Render external DB or self-hosted):
pg_dump "$DATABASE_URL" --format=custom --file=orquanta_$(date +%Y%m%d_%H%M).dump
# Redis (if used as durable state beyond cache/broker): snapshot or rely on Celery idempotency.
```
Store dumps in encrypted object storage; retain per policy. Record timestamp + migration head in the change ticket.

## 4. Deploy — `EXTERNAL`

1. Render: deploy backend service from the tagged commit; verify `/health` returns `healthy`.
2. Cloudflare Pages: `cd v4/frontend && npm run build && npx wrangler pages deploy dist --project-name orquanta-app`.
3. Cloudflare Worker: `npx wrangler deploy` (routes `orquanta.com/*`).
4. Start/verify Celery: `celery -A v4.execution.celery_app worker -Q orquanta.jobs,orquanta.ops` + `beat`.

## 5. Post-deploy verification — `PROCEDURE`

- `curl https://orquanta.com/api/health` → healthy; `/metrics` exposes families.
- Load `https://orquanta.com/app/` → SPA boots; deep link `/app/dashboard` resolves (Pages fallback).
- Auth round-trip (register/login), one goal→job round-trip, one `/v1/models` call.
- Confirm `/app/assets/*.js` returns 200 (no 404) in the browser network tab.

## 6. Rollback — `PROCEDURE`

1. **Backend:** Render → redeploy previous green tag/image. If a migration ran, roll forward with a
   corrective revision (do **not** edit applied migrations); restore DB from §3 dump only if data-safe.
2. **Frontend:** `wrangler pages deploy` the previous `dist` (keep last-known-good build artifact).
3. **Worker:** `wrangler rollback` / redeploy previous version.
4. **Celery:** redeploy previous image; workers are idempotent (safe to restart).
5. Verify §5 checks pass on the rolled-back version.

## 7. Restore (disaster) — `PROCEDURE`

```bash
pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL" orquanta_YYYYMMDD_HHMM.dump
alembic -c alembic.ini upgrade head
# then redeploy backend/worker/pages and run §5.
```

---

**Verified locally this cycle:** routing contract consistency (vite/worker/main.py/_redirects),
app import (336 routes), build, 849-test suite. **Not yet executed:** live deploy/backup/restore (require owner console + credentials).