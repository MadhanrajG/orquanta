# ORQUANTA 2.0 — DATABASE FINAL STATE & PRESERVATION AUDIT

**Timestamp:** `2026-12-09T07:18Z` (`2026-12-09T12:48+05:30`)  
**Branch:** `fix/auth-ux-render-audit`

## 1. Active Production Database Findings
- **Live Legacy Singapore Service (`https://orquanta-sg.onrender.com`):** `/health/readiness` (`2026-12-09T06:46:47Z`) reports `version: "1.0.0"`, `database: true`, `redis: false`, `total_jobs: 0`. Its underlying connection string (`DATABASE_URL`) is not readable via Render's masked config or local env (`DATABASE_URL_SET=False`, `NEON_DATABASE_URL_SET=False`).
- **Broken Legacy US Service (`https://orquanta.onrender.com`):** Fails with PostgreSQL DNS error `could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`.
- **GitHub Secrets (`MadhanrajG/orquanta`):** Contains `NEON_DATABASE_URL` (`2026-04-30`). Whether `orquanta-sg.onrender.com` currently writes to Neon or an uninspected old-account DB requires founder confirmation in the old Render dashboard before connecting the new Render service.
- **New Founder Render Workspace (`tea-dc9ne6t9el5s73f0c32g`):** `0` PostgreSQL databases provisioned (`Hobby` plan, read-only verification).

## 2. Schema, Migrations & Safety Mechanics
- **Authoritative Revision Chain:** [alembic.ini](file:///c:/ai-gpu-cloud/alembic.ini) resolves single head `015_user_email_verification` (`60e61bb5066b_001_initial_schema.py` through `015_user_email_verification.py`), including org ownership (`012_deployment_org`, `014_metering_ledger_and_wizard_org`), composite idempotency (`013_job_idem_composite`), and email verification (`015`).
- **Production Guardrails:** [v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py) rejects SQLite/in-memory DBs when `ENV=production`; [v4/execution/job_db.py](file:///c:/ai-gpu-cloud/v4/execution/job_db.py) uses PostgreSQL connection pooling via `v4.database.pg_pool` (`psycopg2`) alongside async FastAPI `asyncpg`.
- **Backup & Restore Tooling:** [v4/ops/backup.py](file:///c:/ai-gpu-cloud/v4/ops/backup.py), [v4/ops/restore.py](file:///c:/ai-gpu-cloud/v4/ops/restore.py), and [infra/migrate-db.sh](file:///c:/ai-gpu-cloud/infra/migrate-db.sh). No live restore test ran locally against production DB (no external DSN locally; CI verifies migrations `001`–`015` cleanly on PostgreSQL 16).

## 3. Recommended Zero-Data-Loss Migration Strategy
1. **Verify Active DSN:** Confirm in old Render dashboard whether `orquanta-sg.onrender.com` uses `NEON_DATABASE_URL`.
2. **Preserve Old DB Untouched:** Never run `DROP`, `TRUNCATE`, or `alembic downgrade` on active prod DB; run `v4.ops.backup` (`pg_dump`) first.
3. **Cutover Path:** Attach the verified Neon `DATABASE_URL` (plus identical `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `API_KEY_SALT`, `AUDIT_HMAC_KEY`) to the new Render service, or restore a `pg_dump` snapshot into a fresh managed PostgreSQL 16 instance before running `alembic upgrade head`.
