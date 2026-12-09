# ORQUANTA 2.0 — REMAINING BLOCKERS & FOUNDER ACTION REGISTER

**Date:** 2026-12-09T07:48+05:30 (`2026-12-09T02:18Z`)

---

## 1. Strict External Blockers (Cannot Be Resolved Autonomously Under Safety Rules)

| Blocker | Category | Impact | Exact Founder Action Required |
|---|---|---|---|
| **BLK-001 (P0):** Paid Render Worker & Web Plan Boundary | **Billing / Plan Approval** | New workspace `tea-dc9ne6t9el5s73f0c32g` is `Hobby` (`No card on file`, `$0` limit). Render Background Workers (`orquanta-worker`, `orquanta-beat`) have **no free tier** ($7/mo Starter each). | Choose: **(A)** Approve **$0 Free Web Service + Free Key Value Redis + Neon PG** (sleeps after 15m, no Celery workers on Render) OR **(B)** Add billing card & approve `Starter` (`$7/mo` each for web + worker + beat = `$21/mo`). |
| **BLK-002 (P0):** Production Secrets & Active DB Verification | **External Secrets & Data Preservation** | `require_production_config()` requires `DATABASE_URL`, `REDIS_URL`, `JWT_SECRET_KEY`, `ORQUANTA_ENCRYPTION_KEY`, `CORS_ORIGINS` (plus `AUDIT_HMAC_KEY`, `API_KEY_SALT`). Existing values on `orquanta-sg` cannot be read from masked fields or rotated without approval. | Confirm whether `orquanta-sg` uses existing `NEON_DATABASE_URL` and enter existing secrets directly into new Render service Environment UI (or approve generating fresh secrets for a clean DB). |
| **BLK-003 (P1):** Render Account 2FA Disabled | **Account Security** | Founder Render account `orquanta.founder@gmail.com` currently has `2FA / MFA: Disabled` and no backup password. | Enable 2FA/MFA interactively in Render Account Settings before storing production keys/credentials. |
| **BLK-004 (P1):** Cloudflare Worker `BACKEND_URL` Cutover Approval | **Production Routing** | [wrangler.toml](file:///c:/ai-gpu-cloud/wrangler.toml#L9) & [worker.js](file:///c:/ai-gpu-cloud/worker.js) still point `orquanta.com` to old `https://orquanta-sg.onrender.com` (`v1.0.0`) until new backend is deployed & approved. | After new Render `.onrender.com` service is verified live (`200 OK`), approve updating `BACKEND_URL`, `RENDER_API_KEY`, and `RENDER_SERVICE_ID` GitHub Secrets. |
| **BLK-005 (P2):** External Email Delivery (`SMTP_HOST` / `SENDGRID_API_KEY`) & OAuth Client Secrets | **External Integrations** | Verification & password reset links work end-to-end in API/DB, but real email dispatch returns `channel: "none"` without SMTP/SendGrid; Google/GitHub SSO return `not_configured` without client IDs/secrets. | Configure `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASS` (or `SENDGRID_API_KEY`) and optional `GOOGLE_CLIENT_ID`/`SECRET`, `GITHUB_CLIENT_ID`/`SECRET` in Render Env. |
| **BLK-006 (P2):** Live Stripe, Real GPU Providers & Real LLM Inference | **Commercial & Cost Gate** | `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, and Stripe billing fail closed (`503`) by Public Beta design. | Keep disabled for Public Beta; enable only with dedicated sandbox/budget caps and explicit approval. |
