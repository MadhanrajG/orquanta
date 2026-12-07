# OrQuanta — Performance & Load Testing

**Owner:** Platform Engineering / SRE
**Tool:** k6 (`v4/ops/loadtest.js`)
**Launch SLOs:** p95 < 800 ms, error rate < 1% at 2× expected peak.

## 1. Run

```bash
# Staging / production candidate
k6 run -e BASE=https://orquanta.com -e TOKEN=<jwt> \
       -e SLO_P95_MS=800 -e SLO_ERROR_RATE=0.01 v4/ops/loadtest.js

# Local smoke (no token)
k6 run -e BASE=http://127.0.0.1:8000 v4/ops/loadtest.js
```

The script ramps 1 → 10 → 50 → 100 VUs and **fails the run** if p95 latency or
error rate breaches the thresholds (CI-friendly exit code).

## 2. What it covers

| Request | Auth | Purpose |
|---|---|---|
| `GET /api/health` | no | liveness + baseline latency |
| `GET /v1/models` | optional | catalogue read path (cache hot) |
| `GET /api/v1/billing/plans` | yes | authenticated console read |

It is **read-only + mock-safe**: it never triggers real GPU provisioning or paid
inference. For write-path load (goal submission), run in a dedicated staging
tenant with `USE_REAL_PROVIDERS=false`.

## 3. Pass Criteria (Definition of Done)

- [ ] p95 < SLO_P95_MS across the 100-VU stage.
- [ ] `http_req_failed` rate < SLO_ERROR_RATE.
- [ ] No 5xx in logs; DB pool (PgBouncer) not saturated.
- [ ] Celery queue depth recovers to baseline within 2 min post-run.

## 4. Cadence

- **Pre-launch:** full ramp against staging; record results.
- **Per-release:** smoke (10 VUs) in CI.
- **Quarterly:** full ramp + soak (1 h at peak) with on-call.