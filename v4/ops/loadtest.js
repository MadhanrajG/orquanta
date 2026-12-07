// OrQuanta 2.0 - k6 load / performance profile
// ============================================
// Exercises the public + authenticated request mix at increasing VU levels and
// asserts SLOs (p95 latency, error rate). Runs against staging or local; it
// never provisions real GPUs (read-only + goal submission in mock mode).
//
// Usage:
//   k6 run -e BASE=https://orquanta.com -e TOKEN=<jwt> v4/ops/loadtest.js
//   k6 run -e BASE=http://127.0.0.1:8000 v4/ops/loadtest.js   (smoke)
//
// Thresholds encode the launch SLOs; the run FAILS if they are breached.

import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Rate } from 'k6/metrics';

const BASE = __ENV.BASE || 'http://127.0.0.1:8000';
const TOKEN = __ENV.TOKEN || '';

const latency = new Trend('req_duration', true);
const errors = new Rate('errors');

const SLO_P95_MS = Number(__ENV.SLO_P95_MS || 800);
const SLO_ERROR_RATE = Number(__ENV.SLO_ERROR_RATE || 0.01);

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 1,
      stages: [
        { duration: '30s', target: 10 },
        { duration: '1m', target: 50 },
        { duration: '1m', target: 100 },
        { duration: '30s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    'http_req_duration': [`p(95)<${SLO_P95_MS}`],
    errors: [`rate<${SLO_ERROR_RATE}`],
    http_req_failed: [`rate<${SLO_ERROR_RATE}`],
  },
};

function authHeaders(extra) {
  const h = Object.assign({ 'Content-Type': 'application/json' }, extra || {});
  if (TOKEN) h['Authorization'] = `Bearer ${TOKEN}`;
  return h;
}

function record(res, ok) {
  latency.add(res.timings.duration);
  errors.add(!ok);
}

export default function () {
  // 1) Health (public, no auth)
  let res = http.get(`${BASE}/api/health`);
  record(res, check(res, { 'health 200': (r) => r.status === 200 }));

  // 2) Model catalogue (public read)
  res = http.get(`${BASE}/v1/models`, { headers: authHeaders() });
  record(res, check(res, { 'models 200': (r) => r.status === 200 }));

  // 3) Authenticated console read (only when a token is provided)
  if (TOKEN) {
    res = http.get(`${BASE}/api/v1/billing/plans`, { headers: authHeaders() });
    record(res, check(res, { 'plans 200': (r) => r.status === 200 }));
  }

  sleep(1);
}