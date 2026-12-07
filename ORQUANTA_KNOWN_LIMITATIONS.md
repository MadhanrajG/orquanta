# ORQUANTA 2.0 — KNOWN LIMITATIONS AND PUBLIC BETA DISCLOSURES

**Date:** 2026-12-08T00:47+05:30 (`2026-12-07T19:17Z`)

1. **Render Backend Cutover Pending External Config (`P0`):** Live `https://orquanta-sg.onrender.com` remains on `v1.0.0` (`redis: false`) until Render Dashboard attaches `REDIS_URL` and missing secrets (`ORQUANTA_ENCRYPTION_KEY`, `AUDIT_HMAC_KEY`, `API_KEY_SALT`, etc.). Legacy US service `https://orquanta.onrender.com` is broken (`dpg-d79bpo14tr6s73cqtit0-a` unreachable + stale frontend).
2. **Real GPU Provisioning Disabled (`USE_REAL_PROVIDERS=false`):** Intentionally disabled for Public Beta; RunPod/Lambda/CoreWeave/AWS/GCP/Azure adapters and `GET /api/v1/pricing/capabilities` disclose `PROVISIONING VERIFIED: false` when keys are unset or real mode is off.
3. **Real Cloud LLM Inference Disabled (`USE_REAL_INFERENCE=false`):** Intentionally disabled for Public Beta unless owner enables provider API keys (`OPENAI_API_KEY`, `GROQ_API_KEY`, `ANTHROPIC_API_KEY`, AWS Bedrock, or BYOK).
4. **Live Stripe Billing Disabled:** Checkout/subscriptions fail closed (`503`) until owner configures and verifies Stripe sandbox/live keys (`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, price IDs).
5. **Email Verification Delivery External:** SMTP/SendGrid dispatch is implemented (`v4/api/main.py` `_send_transactional_email()`), but real inbox delivery requires `SMTP_HOST` or `SENDGRID_API_KEY` set in Render (`REQUIRE_EMAIL_VERIFICATION` defaults `false` until configured).
6. **Dedicated Object Storage (`S3/R2`) Not Implemented:** Job artifacts are recorded as JSON metadata URL arrays; no S3/Cloudflare R2 upload worker exists yet.
7. **Automated API-Request & Storage Metering Emitters Not Implemented:** `metering_ledger` records GPU compute, inference tokens, and Ergo agent runs, while automatic per-request REST API & object storage billing emitters remain unimplemented.
8. **External Security & Cloud Review Secrets Not Yet Set:** Alibaba Open Code Review (`OCR_LLM_URL`, `OCR_LLM_TOKEN`), OpenCode 2.4.5 (`ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/`OPENCODE_API_KEY`), Founder E2E (`ORQUANTA_E2E_*`), GHCR Trivy container scan, external pentest, and formal SOC 2 Type I/II audit await external credentials/engagement.
9. **Dev-Only Node Advisory & JS/JSX Stack:** `npm audit --omit=dev` passes with `0` runtime vulnerabilities; dev-only `esbuild <=0.24.2` / `vite <=6.4.3` advisories and `tsconfig.json` TypeScript migration are queued for the next maintenance cycle.
