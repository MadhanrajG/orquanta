# OrQuanta — Database Backup & Restore Runbook

**Owner:** Platform Engineering / SRE
**Scope:** Primary PostgreSQL (prod) and SQLite (local/dev)
**Related:** `v4/ops/backup.py`, `v4/ops/restore.py`, `POST_DEPLOYMENT_VERIFICATION_PLAN.md`

## 1. Objectives

- **RTO (Recovery Time Objective):** ≤ 30 min for PostgreSQL restore.
- **RPO (Recovery Point Objective):** ≤ 24 h (daily backups); tighten to ≤ 1 h with WAL archiving.
- Backups are encrypted at rest by the storage provider and access-restricted.

## 2. Backup

### 2.1 Manual

```bash
# PostgreSQL (prod/staging) — requires postgresql-client (pg_dump)
BACKUP_DIR=/var/backups/orquanta python -m v4.ops.backup

# SQLite (local/dev)
python -m v4.ops.backup
```

Output: a timestamped file under `BACKUP_DIR` (default `./backups`):
`orquanta-<UTC>.dump` (pg custom) or `orquanta-<UTC>.sqlite`.

### 2.2 Scheduled (recommended)

- **Render / managed PG:** enable automated daily snapshots + PITR in the provider dashboard.
- **Self-managed:** cron entry (UTC):

```cron
0 2 * * *  cd /app && BACKUP_DIR=/var/backups/orquanta /usr/local/bin/python -m v4.ops.backup >> /var/log/orquanta-backup.log 2>&1
```

- Upload dumps to off-host object storage (e.g., S3 with SSE) and set lifecycle retention ≥ 35 days.

## 3. Restore

```bash
# PostgreSQL
RESTORE_CONFIRM=yes DATABASE_URL=postgres://... python -m v4.ops.restore /var/backups/orquanta/orquanta-YYYYMMDDTHHMMSSZ.dump

# SQLite (auto snapshots the current file to *.pre-restore-<ts>.db first)
RESTORE_CONFIRM=yes python -m v4.ops.restore ./backups/orquanta-YYYYMMDDTHHMMSSZ.sqlite
```

The restore tool is **fail-closed**: it refuses to run without `RESTORE_CONFIRM=yes`
and validates the backup is present and non-empty before touching the datastore.

## 4. Post-Restore Verification

1. `curl -fsS https://orquanta.com/api/health` → `{"status":"healthy"}`.
2. `python -m v4.ops.backup` succeeds (DB writable).
3. Log in as an admin user; confirm `GET /api/v1/billing/subscription` returns.
4. Check `schema_versions` matches the expected head (Alembic).
5. Reconcile the most recent job/usage counts against pre-incident metrics.

## 5. Drill Cadence

- **Monthly:** restore latest backup into a scratch DB; run verification steps; record RTO.
- **Quarterly:** full game-day (simulate data loss) with on-call; update this runbook.

## 6. Security Notes

- Backups contain PII and BYOK ciphertext — treat as sensitive; encrypt and restrict.
- `ORQUANTA_ENCRYPTION_KEY` must be escrowed separately; without it BYOK secrets are unrecoverable.
- Never log connection strings or key material (the ops tools log paths/sizes only).