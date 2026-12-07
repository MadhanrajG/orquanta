# ORQUANTA 2.0 — DATABASE AND RECOVERY REPORT

**Date:** 2026-12-07  
**Alembic Head:** `015_user_email_verification` (`v4/alembic/versions/015_user_email_verification.py`)  
**Protected Files Status:** `v4/alembic/env.py` untouched.

---

## 1. PostgreSQL Architecture & Connection Pooling

- **Async Engine (`v4/database/models.py`):** Configured for PostgreSQL (`asyncpg` URL normalization) with `pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`. Rejects SQLite fallback in production (`v4/startup_validator.py`).
- **Synchronous Pooled Connections (`v4/database/pg_pool.py`, `v4/execution/job_db.py`):** Uses `psycopg2.pool.ThreadedConnectionPool` (`PG_POOL_MINCONN=1`, `PG_POOL_MAXCONN=10`, `connect_timeout=10`) with `_PooledConnectionProxy` rollback-on-return semantics for Celery workers and sync DB helpers.
- **Schema Integrity & Indexes:** Migrations `001`–`015` form a single linear chain verified by `test_migration_roundtrip.py` and `test_migration_verification.py`. Migration `014` adds `wizard_sessions.organization_id` (`ix_wizard_sessions_org_id`) and append-only `metering_ledger` (`ix_metering_ledger_org_idem`, `ix_metering_ledger_org_created`, `ix_metering_ledger_resource`); Migration `015` adds `users.email_verified` and `users.email_verified_at`.

---

## 2. Backup, Restore & Migration Rollback

- **Backup Tool (`v4/ops/backup.py`, `LOCALLY VERIFIED` logic):** Supports fail-closed `pg_dump --no-owner --format=custom` for PostgreSQL and consistent `sqlite3` backup API for dev SQLite, writing timestamped artifacts to `BACKUP_DIR`.
- **Restore Tool (`v4/ops/restore.py`, `docs/DB_BACKUP_RESTORE_RUNBOOK.md`):** Implemented for staging/production recovery drills; live PostgreSQL 16 backup/restore drill **REQUIRES EXTERNAL ACCESS**.
- **Rollback Strategy:** Migration `015_user_email_verification.py` and `014_metering_ledger_and_wizard_org.py` implement explicit `downgrade()` steps (`alembic -c v4/alembic.ini downgrade -1`), verified by `test_migration_roundtrip.py`, paired with a mandatory pre-migration snapshot via `python -m v4.ops.backup`.
- **Object Storage Note:** Job `artifacts` currently store URL metadata JSON arrays; a dedicated S3/R2 object upload service is **NOT IMPLEMENTED**.
