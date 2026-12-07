# ORQUANTA 2.0 — ROLLBACK AND RECOVERY RUNBOOK

**Updated:** 2026-12-08T00:47+05:30 (`2026-12-07T19:17Z`)

---

## 1. Application Rollback (Web, Worker, Edge)

1. **Render Backend Rollback:** In Render Dashboard (`orquanta-sg`, `orquanta-worker`, `orquanta-beat`), select the previous verified deploy and click **Rollback to this deploy** (or redeploy prior verified GHCR digest from `ghcr.io/madhanrajg/orquanta:<previous-sha>`).
2. **Cloudflare Pages / Worker Rollback:**
   - Pages: In Cloudflare Dashboard → Workers & Pages → `orquanta-app` → Deployments → **Rollback to this deployment**.
   - Worker: Check out prior verified commit and run `npx wrangler deploy` (or revert PR cleanly on `main` so `deploy.yml` redeploys).

---

## 2. Database Migration Rollback & Snapshot Restore

- **Schema Downgrade (`015` → `014` → `013`):**
  1. Pause Celery workers (`orquanta-worker`, `orquanta-beat`) and scale web concurrency down or enable maintenance response.
  2. Run `alembic -c v4/alembic.ini downgrade -1` (reverts `015_user_email_verification` cleanly; `-2` reverts `014_metering_ledger_org`).
- **Full Snapshot Restore (`v4/ops/backup.py` & `v4/ops/restore.py`):**
  1. Take pre-migration snapshots with `python -m v4.ops.backup`.
  2. Restore via `python -m v4.ops.restore --backup-file <path-to-dump>` against target `DATABASE_URL` (see `v4/docs/DB_BACKUP_RESTORE_RUNBOOK.md`). Note live PostgreSQL 16 restore drill requires external DB credentials.

---

## 3. Emergency Runtime Controls & DLQ Recovery

- **Emergency Stop All Provisioning / Inference (`POST /api/v1/agents/emergency-stop` or `POST /admin/emergency-stop`):** Admin passes `confirm="CONFIRM_EMERGENCY_STOP"` + reason to halt `SafetyGovernor` execution immediately.
- **Celery Dead-Letter Queue (`orquanta:dlq`):** Permanently failed Celery tasks write `event_type="dead_letter"` rows into `job_events` and push JSON failure payloads onto Redis list `orquanta:dlq` (`LRANGE orquanta:dlq 0 50`) for inspection/replay.
- **Orphaned GPU Pod Recovery:** `v4/execution/reconciler.py` polls running instances and cleans failed/orphaned pods; `BaseGPUProvider.verify_terminated()` confirms termination.
