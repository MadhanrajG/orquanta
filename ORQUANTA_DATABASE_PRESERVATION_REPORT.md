# ORQUANTA 2.0 — DATABASE PRESERVATION & MIGRATION REPORT

**Date:** 2026-12-09T07:48+05:30 (`2026-12-09T02:18Z`)  
**Target Architecture:** PostgreSQL 16 (Authoritative DB) + Alembic (`001`–`015`, Head `015_user_email_verification`) + Redis 7 (Revocation & Celery Broker)

---

## 1. Existing Database & Redis Reality Assessment

| Component | Evidence Observed | Status | Notes |
|---|---|---|---|
| **Active Production PostgreSQL (`orquanta-sg.onrender.com`)** | `GET /health/readiness` returns `database: true`, `total_jobs: 0`, `total_cost_usd: 0`, `version: "1.0.0"`; GitHub Secret `NEON_DATABASE_URL` exists (`2026-04-30`). | **Not Directly Accessible Locally / Requires Founder Confirmation** | Direct `DATABASE_URL` value is never exposed by Render or GitHub Secrets. Must confirm with founder whether `orquanta-sg` connects to Neon (`NEON_DATABASE_URL`) or a Render Postgres DB and verify whether user rows exist before migration. |
| **Legacy US Render DB (`orquanta.onrender.com`)** | `GET /api/health` returns `database.healthy: false` (`could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`). | **Verified Expired / Unreachable** | Free Render Postgres expires cleanly after 30–90 days; validates why persistent Neon PostgreSQL or paid Render Postgres is preferred. |
| **New Render Account DB & Redis (`tea-dc9ne6t9el5s73f0c32g`)** | `GET /v1/postgres` (`Count: 0`), `GET /v1/key-value` (`Count: 0`). | **Not Provisioned (Awaiting Approval)** | Preserves zero risk of overwriting or duplicating production data until founder chooses Neon reuse vs. fresh provisioning + `pg_dump` ([infra/migrate-db.sh](file:///c:/ai-gpu-cloud/infra/migrate-db.sh)). |
| **Alembic Migration Chain (`001`–`015`)** | Verified locally (SQLite) and in CI (`PostgreSQL 16 Integration`, `test_migration_roundtrip.py`). `014_metering_ledger_org` respects PostgreSQL `VARCHAR(32)` `alembic_version.version_num`. | **Verified & Tested** | Safe to run `alembic upgrade head` on target DB only after pre-migration backup (`python -m v4.ops.backup`). |

---

## 2. Preservation & Cutover Protocol (Zero Data Loss)

1. **Before Connecting Any Database:** Do **not** alter `NEON_DATABASE_URL` or drop/overwrite any old database.
2. **If `NEON_DATABASE_URL` Is Active:** Confirm in the old Render dashboard (interactively by founder) that `orquanta-sg` uses the same Neon connection string; attaching the identical `NEON_DATABASE_URL` + identical `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `API_KEY_SALT`, and `AUDIT_HMAC_KEY` to the new Render account preserves 100% of users, organizations, API keys, and BYOK records with zero copy lag.
3. **If Old Account Uses a Render `dpg-...` Instance:** Take a full `pg_dump` via [infra/migrate-db.sh](file:///c:/ai-gpu-cloud/infra/migrate-db.sh), restore into target Neon/Render PostgreSQL, verify row counts (`users`, `organizations`, `api_keys`, `jobs`, `metering_ledger`), run `alembic -c v4/alembic.ini upgrade head`, and preserve the old DB untouched as rollback.
4. **Redis Persistence Note:** Redis stores ephemeral `blacklist:access:{jti}` revocations (TTL ≤ `15m`), rate-limit windows, OAuth single-use handoff nonces (`60s`), and transient Celery queues (authoritative job state lives in PostgreSQL). A fresh Render Key Value (Redis) instance starts clean with zero customer data loss.
