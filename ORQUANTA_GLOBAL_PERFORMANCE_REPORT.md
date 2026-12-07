# ORQUANTA 2.0 — GLOBAL PERFORMANCE AND CAPACITY REPORT

**Date:** 2026-12-08T00:47+05:30 (`2026-12-07T19:17Z`)  
**Scope:** API latency, event-loop concurrency bottlenecks, database pooling, Redis/Celery throughput, frontend bundle sizing, CDN caching.

---

## 1. Controlled Concurrency Load Test (Before vs. After Fix)

**Test Harness:** `httpx.AsyncClient(transport=ASGITransport(app=app))` (`n=60` requests per endpoint, `concurrency=12`, single local FastAPI process on Windows workstation with SQLite + live external RunPod/Vast.ai pricing refresh on cold cache).

| Endpoint | Before Optimization (`n=60, conc=12`) | After Optimization (`n=60, conc=12`) | Speedup / Notes |
|---|---|---|---|
| `GET /api/health` | `0.6 rps`, `p50=17512.43ms`, `p95=23414.87ms`, `p99=23422.71ms` (`200: 60`) | **`12.1 rps`, `p50=22.66ms`, `p95=4842.06ms`, `p99=4843.99ms`** (`200: 60`) | **~772x faster median latency.** Eliminated synchronous event-loop blocking via `asyncio.to_thread(_build_health_data)` + 5s TTL + `asyncio.Lock` single-flight refresh (`v4/api/main.py`). |
| `GET /v1/models` | `0.4 rps`, `p50=28080.38ms`, `p95=35141.89ms`, `p99=46684.97ms` (`200: 60`) | **`17.2 rps`, `p50=67.21ms`, `p95=3179.23ms`, `p99=3208.64ms`** (`200: 60`) | **~418x faster median latency.** Offloaded Ollama/local HTTP & adapter `discover_models()` probes to `asyncio.to_thread` with 10s TTL + single-flight lock (`v4/api/routers/inference.py`). |
| `GET /api/v1/pricing/capabilities` | `66.3 rps`, `p50=52.08ms`, `p95=232.14ms`, `p99=660.35ms` (`200: 60`) | **`92.0 rps`, `p50=42.66ms`, `p95=216.80ms`, `p99=455.33ms`** (`200: 60`) | Pure in-memory registry matrix; sub-50ms median. |
| `GET /api/v1/pricing?limit=20` | `24.7 rps`, `p50=13.52ms`, `p95=2246.00ms` (`200: 60`) | **`15.8 rps`, `p50=15.40ms`, `p95=3124.89ms`** (`200: 60`) | `15ms` cached; `p95` reflects 60s background refresh polling RunPod GraphQL + Vast.ai HTTPS APIs. |

---

## 2. Frontend Bundle, Asset & Edge Caching

- **Vite Production Build (`v4/frontend/dist`, measured `9.86s`):**
  - Core shell entry `index-BdDbIALY.js`: `435.88 kB` (`136.06 kB` gzip).
  - Route-level `React.lazy()` code splitting active across 32 pages (`LandingPage` `35.74 kB`, `Dashboard` `13.98 kB`, `BillingPage` `12.88 kB`, `ModelHubPage` `30.49 kB`, `EarthGlobe3D` `14.96 kB`; Recharts chunk `368.00 kB` / `102.05 kB` gzip only loaded on chart views).
- **Cloudflare Edge & CDN (`worker.js`):**
  - `/` served from edge Worker (`0.34s` cold probe observed); `/app/*` proxied to Cloudflare Pages CDN with `Cache-Control: no-store` on HTML and content-hashed `/assets/*`.
  - Cold-start protection: `worker.js` enforces 25s upstream timeouts and converts Render spin-up HTML into JSON `503` (`Retry-After: 5`) instead of hanging/leaking Render pages.

---

## 3. Capacity Assumptions, Bottlenecks & Scaling Recommendations

- **Current Bottleneck:** Single-instance Render origin (`orquanta-sg.onrender.com`) currently lacks managed Redis (`redis: false`) and Celery workers (`orquanta-worker`, `orquanta-beat`) and sits on `v1.0.0`. Global uninterrupted availability cannot be claimed until multi-instance `starter`/paid always-on backend + PostgreSQL pool + Redis + Celery workers are active.
- **Database Pooling:** Async SQLAlchemy configured with `pool_size=10`, `max_overflow=20`, `pool_pre_ping=True`; sync workers use `psycopg2.pool.ThreadedConnectionPool` (`minconn=1`, `maxconn=10`, `connect_timeout=10`).
- **Availability Target & Next Scaling Steps:**
  1. Target **99.5% Public Beta SLO** once `orquanta-sg` moves off sleeping free tier to always-on `starter` + managed PostgreSQL + managed Redis + Celery worker/beat.
  2. Run multi-worker Locust/k6 load test against staging PG16 + Redis7 (`>100` RPS sustained) prior to General Availability.
