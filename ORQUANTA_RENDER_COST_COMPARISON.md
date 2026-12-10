# ORQUANTA 2.0 — RENDER COST & CAPABILITY COMPARISON

**Timestamp:** `2026-12-09T07:18Z` (`2026-12-09T12:48+05:30`)

| Dimension | Option A: `$0/mo` Development / Beta Architecture | Option B: Full `render.yaml` Production Architecture |
|---|---|---|
| **Web Service (`orquanta`)** | Render **Free** Web Service (`$0/mo`, 512 MB RAM, sleeps after 15m inactivity, ~45s cold wake) | Render **Starter** Web Service (`$7/mo`, always-on, zero cold start) |
| **Celery Worker (`orquanta-worker`)** | **Unavailable** (Render offers **no `$0` free tier** for background workers) | Render **Starter** Background Worker (`$7/mo`) |
| **Celery Beat (`orquanta-beat`)** | **Unavailable** (Render offers **no `$0` free tier** for Beat workers) | Render **Starter** Background Worker (`$7/mo`) |
| **Redis / Key Value** | Render **Free** Key Value (`$0/mo`, 25 MB, ephemeral/no persistence — sufficient for 15m JWT revocation/rate limits, resets on restart) | Render **Starter** Key Value (`~$10/mo`, 256 MB persistent) or external managed Redis |
| **PostgreSQL Database** | External **Neon Free Tier** (`$0/mo`) or Render Free PG (`$0/mo`, **expires after 30 days**) | Persistent **Neon Paid/Launch** or Render Managed Postgres (**`$7+/mo`**, non-expiring + daily backups) |
| **Frontend & Edge Proxy** | Cloudflare Pages + Worker Free Tier (`$0/mo`) | Cloudflare Pages + Worker (`$0/mo` Free / optional `$5/mo` Workers Paid) |
| **Optional Email / Providers / Inference** | Disabled (`$0/mo`, email links fail cleanly as unconfigured, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`) | SMTP/SendGrid + cloud GPU/LLM usage-billed separately when explicitly enabled |
| **Estimated Recurring Base Cost** | **`$0/mo`** (Web + Auth + Sync API + Frontend + PG + Ephemeral Redis only) | **`~$21/mo`** for 3 Starter compute services (`orquanta` + `worker` + `beat`), or **`~$38+/mo`** including persistent managed DB + Starter Redis |
| **Customer Readiness Impact** | Auth, API keys, sync read APIs, and `https://orquanta.com` UI work; queued durable Celery GPU jobs remain `queued` until worker runs (`REQUIRE_DURABLE_QUEUE=true` or async fallback if disabled) | Full 24/7 always-on API, zero cold-start login, real Celery worker execution, and 60s reconciler + 2m provider health Beat loops |
