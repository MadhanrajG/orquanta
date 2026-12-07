# ORQUANTA 2.0 — STAGING VALIDATION REPORT

**Date:** 2026-12-07  
**Staging Preflight Tool:** `v4/scripts/verify_staging_infra.py`  
**Docker Staging Stack:** `docker-compose.prod.yml` / `docker-compose.dev.yml` / `.github/workflows/deploy.yml` (`staging-services-integration`)

---

## 1. Automated Staging-Flow Verification (Local SQLite + Test Doubles)

| Check / Suite | Command Executed | Observed Result | Classification |
|---|---|---|---|
| **Launch Hardening, Email Verification, Pipeline, & Migration 015 (10 files)** | `pytest v4/tests/test_launch_hardening.py v4/tests/test_migration_roundtrip.py v4/tests/test_migration_verification.py v4/tests/test_api.py v4/tests/test_security_remediation.py v4/tests/test_phase2_hardening.py v4/tests/test_phase3_product_truth.py v4/tests/test_spa_fallback.py v4/tests/test_frontend_serving.py v4/tests/test_orquanta_2_0_completion.py -v --tb=short` | **`123 passed, 3 warnings` in `97.63s`** | **LOCALLY VERIFIED** |
| **Playwright Real Browser Journeys (Public `/` + `/app/` + Journeys A–F + 6 Responsive Widths)** | `pytest v4/tests/test_phase3_browser_customer_journeys.py v4/tests/test_browser_journeys_e2e.py -v --tb=short` | **`2 passed, 1 warning` in `151.40s`** (post-final-edit; zero JS/console/asset/5xx errors) | **LOCALLY VERIFIED** (browser + Uvicorn + SQLite) |
| **GitHub CI Service Containers (PostgreSQL 16 + Redis 7 + Celery Worker/Beat + Playwright)** | `main` runs `47874640222` & `47874640221` @ `b7d4afa` (PR `#3` @ `c42bb33`): all backend, frontend, migration `001`–`015`, PG16+Redis7+Celery staging gates, security scans, and Browser E2E passed | **`completed / success`** | **CI VERIFIED** |

---

## 2. Live Staging / External Credential Gate (`STAGING VERIFIED` Remaining Items)

GitHub Actions ephemeral PG 16 + Redis 7 + Celery Worker/Beat staging gates are **CI VERIFIED** (`47874640222` & `47874640221`), whereas a persistent hosted staging/production environment with real S3 object storage, SMTP email delivery, and live GPU/LLM/Stripe sandbox credentials **REQUIRES EXTERNAL ACCESS**:
1. Configure Render (`orquanta-sg`) environment variables and managed Redis (`REDIS_URL`, `ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`) so `require_production_config()` passes startup.
2. Verify worker restart recovery and `orquanta:dlq` push against live Redis 7 (`test_live_distributed_e2e.py`, `test_postgresql_integration.py`, `test_redis_celery_integration.py`).
3. Verify `SMTP_HOST` / `SENDGRID_API_KEY` delivery, Stripe sandbox webhooks, and capped-budget RunPod + Groq/OpenAI/Bedrock staging runs.
