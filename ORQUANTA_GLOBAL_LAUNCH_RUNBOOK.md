# ORQUANTA 2.0 — GLOBAL LAUNCH & OPERATIONS RUNBOOK

**Date:** 2026-12-07  
**Target Domain:** `https://orquanta.com/` (Edge Worker -> Render/Oracle Backend + Cloudflare Pages SPA)

---

## 1. Pre-Release Gate Sequence (Owner Authorization Required for External Actions)

1. **Git & CI Gate:** Commit/review `uiux/premium-redesign` (or cut verified tag/branch without touching `v4/alembic/env.py` or `v4/tests/conftest.py`), merge PR `#3` into `main` only after all CI jobs pass (`test`, `frontend-test`, `security-scan` incl. `pip-audit` + `npm audit --omit=dev`, `staging-services-integration` PG16+Redis7+Celery, `browser-e2e`).
2. **Database Snapshot & Migration:** Take a pre-migration PostgreSQL backup (`python -m v4.ops.backup`), then execute `python -m v4.database.migrate --revision head` (reaches `015_user_email_verification`).
3. **Production Runtime Flags (`render.yaml` / `docker-compose.prod.yml`):** Verify `ENV=production`, `DEMO_MODE=false`, `ORQUANTA_DEMO_MODE=false`, `REQUIRE_DURABLE_QUEUE=true`, `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, valid `ORQUANTA_ENCRYPTION_KEY`, `JWT_SECRET_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, and explicit `CORS_ORIGINS`.
4. **Workers, Beat & Monitoring:** Ensure `orquanta-worker` (`-Q orquanta.jobs,orquanta.ops`), `orquanta-beat` (`reconcile-stuck-jobs` 60s, `reconcile-deployments` 300s, `check-provider-health` 120s, `cleanup-outbox` 10s), and Prometheus alerts (`v4/infra/prometheus.yml`, `prometheus_alerts.yml`) are running.

---

## 2. Incident, Provider Outage & Rollback Procedures

- **Failed Release / Bad Migration Rollback:** Pause web/worker ingress, roll back web/worker container image to previous verified GHCR/Render digest, and if schema rollback is required, execute `alembic -c v4/alembic.ini downgrade <prev_rev>` or restore snapshot via `v4/ops/restore.py`.
- **Emergency Kill Switch (`POST /api/v1/admin/emergency-stop`):** Admin calls endpoint with `{"confirm": "CONFIRM_EMERGENCY_STOP", "reason": "..."}` to immediately halt agent execution and `/v1/chat/completions` routing across `SafetyGovernor`.
- **Dead-Letter Queue Inspection (`orquanta:dlq`):** Permanent task exhaustion appends `event_type="dead_letter"` to `job_events` and pushes JSON failure envelopes to Redis key `orquanta:dlq` (`LRANGE orquanta:dlq 0 50`).
- **Provider Outage / Stuck Pods:** `v4/execution/reconciler.py` polls `get_instance_status()` and `deployment_reconciler.py` invokes `BaseGPUProvider.verify_terminated()`; verify active provider API keys and check `GET /api/v1/provider-health`.
