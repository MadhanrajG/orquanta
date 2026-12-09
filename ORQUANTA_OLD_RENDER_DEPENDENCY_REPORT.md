# ORQUANTA — OLD RENDER INFRASTRUCTURE DEPENDENCY REPORT

**Audit Date:** 2026-12-08T12:22+05:30 (`2026-12-08T06:52Z`)  
**Scope:** Repository-wide static audit + live endpoint probes + GitHub Secrets metadata audit (`MadhanrajG/orquanta`)

---

## 1. Old Render Services & Origins Identified

| Old Resource | Identifier / URL | Observed Runtime State | Role in Current Stack |
|---|---|---|---|
| **Old Primary Backend (Singapore)** | `https://orquanta-sg.onrender.com` | **LIVE (`version: 1.0.0`)** — `/api/health` returns `200`; `/health/readiness` returns `database: true`, `redis: false`, `jwt_secret: true`, `total_jobs: 0`, `score: 2/6`; `/api/v1/pricing/capabilities` & `/api/v1/auth/me` return `404` | Active production `BACKEND_URL` target proxied by Cloudflare Worker `orquanta-proxy`. |
| **Hardcoded Old Render Service ID** | `srv-d7oscspj2pic73db5vo0` | Hardcoded in legacy deploy workflow | Target of deprecated `deploy/github_actions/deploy.yml` deploy API call. |
| **Broken Legacy Backend (US)** | `https://orquanta.onrender.com` | **DEGRADED** — PostgreSQL lookup fails (`could not translate host name "dpg-d79bpo14tr6s73cqtit0-a"`), `redis: false`, stale SPA crashes (`Crown is not defined`) | Orphaned legacy service on old Render account; not used by `orquanta.com` Worker. |
| **Expired / Missing Render Postgres** | `dpg-d79bpo14tr6s73cqtit0-a` | Unreachable (`Name or service not known`) | Referenced by broken `orquanta.onrender.com` runtime error output. |

---

## 2. Exact File-Level References to Old Render Infrastructure

| File | Line(s) | Old Render Reference | Action Needed After Migration Validation |
|---|---|---|---|
| [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9) | `9` | `BACKEND_URL = "https://orquanta-sg.onrender.com"` | Update to new verified `.onrender.com` backend URL (requires explicit routing-change approval before deploying Worker). |
| [worker.js](file:///c:/ai-gpu-cloud/worker.js#L15) | `15, 172, 580, 631, 653` | Fallback string `"https://orquanta-sg.onrender.com"` | Update fallback URL to match new verified Render Web Service URL when routing cutover is approved. |
| [deploy-worker.ps1](file:///c:/ai-gpu-cloud/deploy-worker.ps1#L34) | `34` | `$BACKEND_URL = "https://orquanta-sg.onrender.com"` | Update fallback backend URL to new Render Web Service URL. |
| [.github/workflows/deploy.yml](file:///c:/ai-gpu-cloud/.github/workflows/deploy.yml#L480-L491) | `480–491` | Uses `${{ secrets.RENDER_API_KEY }}` and `${{ secrets.RENDER_SERVICE_ID }}` | Replace GitHub Secrets with new founder account API key and new Render Web Service ID **only after** new service is validated. |
| [deploy/github_actions/deploy.yml](file:///c:/ai-gpu-cloud/deploy/github_actions/deploy.yml#L78-L85) | `78–85` | Hardcoded `"https://api.render.com/v1/services/srv-d7oscspj2pic73db5vo0/deploys"` + `RENDER_API_KEY` | Remove hardcoded `srv-d7oscspj2pic73db5vo0`; use `${{ secrets.RENDER_SERVICE_ID }}` or retire redundant legacy workflow. |
| [infra/cloudflare_setup.sh](file:///c:/ai-gpu-cloud/infra/cloudflare_setup.sh#L10) | `10, 30–31` | `RENDER_TARGET="orquanta-sg.onrender.com"` | Update documentation/target reference to new Render service hostname. |
| [infra/worker/orquanta-proxy.js](file:///c:/ai-gpu-cloud/infra/worker/orquanta-proxy.js#L3-L42) | `3, 7, 18, 42` | `RENDER_ORIGIN = "https://orquanta-sg.onrender.com"` | Update legacy proxy reference after cutover. |
| [infra/worker/deploy-worker.sh](file:///c:/ai-gpu-cloud/infra/worker/deploy-worker.sh#L41) | `41` | Echo reference to `orquanta-sg.onrender.com` | Update post-cutover. |
| [infra/oracle/update-backend.sh](file:///c:/ai-gpu-cloud/infra/oracle/update-backend.sh#L66-L76) | `66, 76` | Rollback note referencing `orquanta-sg.onrender.com` | Update post-cutover. |

---

## 3. GitHub Repository Secrets Inventory (Key Names & Timestamps Only)

Verified via `gh secret list --repo MadhanrajG/orquanta` and `gh variable list --repo MadhanrajG/orquanta`:

- **Secrets Present:**
  - `CLOUDFLARE_API_TOKEN` (`2026-04-30T08:51:28Z`) — Cloudflare Worker & Pages deployment (preserve unchanged).
  - `NEON_DATABASE_URL` (`2026-04-30T08:45:07Z`) — Persistent external PostgreSQL URL (usable across Render account transfer without moving data if confirmed as active DB).
  - `RENDER_API_KEY` (`2026-04-30T06:03:06Z`) — **Bound to OLD Render account** (preserve until post-cutover verification, then replace with new founder-account key).
  - `RENDER_SERVICE_ID` (`2026-04-30T06:03:07Z`) — **Bound to OLD Render account** (preserve until post-cutover verification, then replace with new Render service ID).
- **Repository Variables Present:** None (`0`).

---

## 4. Decommission Guardrail (Do Not Execute Prematurely)

Per strict migration rules:
- **DO NOT** delete, suspend, or overwrite `orquanta-sg.onrender.com`, `orquanta.onrender.com`, old databases, or old credentials until the new Render deployment under `orquanta.founder@gmail.com` passes full health, database integrity, Redis/Celery, authentication, and E2E validation, and Cloudflare routing cutover is explicitly approved.
- Note: [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9), [worker.js](file:///c:/ai-gpu-cloud/worker.js), and [.github/workflows/deploy.yml](file:///c:/ai-gpu-cloud/.github/workflows/deploy.yml) remain intentionally pointed at `orquanta-sg.onrender.com` during Phase 1–2 so production traffic at `https://orquanta.com` stays uninterrupted.
