# ORQUANTA 2.0 — BACKGROUND PROCESSING & RUNTIME READINESS

**Timestamp:** `2026-12-10T07:03Z`

## 1. Liveness vs. Readiness & Dependency Visibility ([main.py](file:///c:/ai-gpu-cloud/v4/api/main.py#L1557-L2023))
- **`/api/health` & `/health`:** Distinguishes `application_healthy` (`database.healthy`) from `infrastructure_healthy` (`database.healthy && (redis.healthy if ENV=production else True)`), and reports explicit `dependencies` (`database`, `redis`, `celery`, `local_model`, `external_providers`) + `degraded_features[]` (`database_unavailable`, `redis_unavailable`, `celery_unavailable`, `local_model_unavailable`, `external_gpu_providers_unconfigured_or_mock`). Web health never falsely marks `celery` or `redis` `ok` when down.
- **`/health/readiness`:** Scores `jwt_secret`, `runpod`, `llm`, `stripe`, `database`, `redis` (`score/6`, `ready` flag, pipeline job stats). Currently live `https://orquanta-sg.onrender.com/health/readiness` returns `version: "1.0.0"`, `score: 2/6` (`database: true`, `redis: false`).

## 2. Durable Queue, Outbox & Recovery Mechanisms
- **Authoritative State ([job_db.py](file:///c:/ai-gpu-cloud/v4/execution/job_db.py)):** Strict state machine (`queued -> provisioning -> booting -> running -> completing -> completed | failed | cancelled`) stored in PostgreSQL (`pg_pool` sync connections for Celery workers + `asyncpg` for FastAPI).
- **Fail-Closed vs. Outbox ([durable_pipeline.py](file:///c:/ai-gpu-cloud/v4/execution/durable_pipeline.py#L51-L157)):** In `ENV=production` / `staging` (unless `REQUIRE_DURABLE_QUEUE=false`), missing `REDIS_URL` or broker dispatch failure raises `QueueUnavailableError` (`503`) rather than silently dropping to in-memory asyncio. Transient broker failures write to `insert_outbox_event` (`job_events`: `outbox_queued`) and `audit_log`.
- **Celery Worker & Beat ([celery_app.py](file:///c:/ai-gpu-cloud/v4/execution/celery_app.py)):** Queues `orquanta.jobs` & `orquanta.ops`; heartbeat leases (`JOB_HEARTBEAT_LEASE_MINUTES=5`); dead-letter push to `orquanta:dlq`; secret values stripped from `provider_health` `last_error` logs.
- **Render Hosting Note:** Verified green in GitHub Actions Linux containers (`Redis 7 + Celery`: `35 passed, 0 skipped`; `Live Staging Stack`: `39 executed, 0 skipped`), **not running live yet** on Render (`orquanta-sg` has `redis: false`; new `tea-dc9ne6t9el5s73f0c32g` has `0` resources and `Hobby` has no free worker tier).
