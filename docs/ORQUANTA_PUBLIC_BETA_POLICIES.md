# ORQUANTA 2.0 — PRODUCTION & PUBLIC BETA POLICIES BASELINE

**Effective Date:** Public Beta / Release Readiness Baseline  
**Operator Domain:** `https://orquanta.com`  
**Status:** Drafted baseline policies for founder/legal review before paid billing or general availability activation.

---

## 1. Privacy Policy (Baseline Scope)
- **Data Collected:** Account email, organization name, hashed credentials (`bcrypt`), OAuth identifiers (if enabled), audit log events (`tenant_id`, action timestamps, redacted IPs), API key hashes (`SHA-256` prefix-only lookup), encrypted BYOK provider keys (`Fernet`), and submitted workload/inference prompts.
- **No Unconsented Advertising Trackers:** Cookie consent ([ConsentBanner.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/components/ConsentBanner.jsx)) defaults strictly to `necessary: true`, gating optional analytics/marketing categories cleanly.
- **Deletion & Access:** Workspace owners can revoke API keys, delete RAG knowledge documents, and request account deactivation (`is_active = false`).

## 2. Terms of Service (Public Beta)
- Public Beta operates with `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`, and live Stripe charges disabled until explicit founder activation.
- Organizations remain responsible for any third-party cloud provider accounts or BYOK keys voluntarily connected when real-provider mode is enabled.

## 3. Acceptable Use Policy (AUP)
- Prohibited: cryptomining, abusive network scanning, SSRF/lateral-movement attempts against cloud metadata (`169.254.169.254`), unauthorized credential stuffing, or unapproved autonomous disk modification in production.
- Automated Enforcement: Policy engine (`SafetyGovernor`), SSRF IP-pinned `safe_request`, login rate limiter, and workspace path containment.

## 4. Refund, Cancellation & GPU Billing Policy
- Subscriptions and metered GPU charges do not initiate until Stripe configuration (`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, price IDs) is verified and enabled by the founder.
- Checkout endpoints fail closed (`503`) rather than issuing unverified charges or fake invoices.

## 5. Data Retention & Security Incident Handling
- **Retention:** Revoked JWT `jti` entries persist in Redis until natural token expiration (`15 min` default); PostgreSQL audit logs and `metering_ledger` rows retain cryptographic/idempotency integrity.
- **Security Incident Handling:** Admin emergency stop (`POST /api/v1/agents/emergency-stop` / `/admin/emergency-stop`) halts autonomous provisioning immediately; pre-migration backups ([v4/ops/backup.py](file:///c:/ai-gpu-cloud/v4/ops/backup.py)) and rollback procedures ([ORQUANTA_DEPLOYMENT_RUNBOOK.md](file:///c:/ai-gpu-cloud/ORQUANTA_DEPLOYMENT_RUNBOOK.md)) govern recovery.
