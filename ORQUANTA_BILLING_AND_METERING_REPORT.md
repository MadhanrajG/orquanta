# ORQUANTA 2.0 — BILLING AND METERING REPORT

**Date:** 2026-12-07  
**Schema Revision:** `014_metering_ledger_org` (`v4/alembic/versions/014_metering_ledger_and_wizard_org.py`)  
**Modules Audited:** `v4/database/persistence.py`, `v4/billing/stripe_integration.py`, `v4/api/routers/{billing,usage}.py`, `v4/frontend/src/pages/BillingPage.jsx`

---

## 1. Metering Ledger & Cost Attribution

- **Append-Only Idempotent Ledger (`metering_ledger`):** Enforces unique constraint `ix_metering_ledger_org_idem` on `(organization_id, idempotency_key)` plus indexes `ix_metering_ledger_org_created` and `ix_metering_ledger_resource`.
- **Implemented Metering Emitters (`LOCALLY VERIFIED`):**
  - GPU compute (`job:{job_id}:compute`, unit `gpu_hours`) from `v4/execution/tasks.py`.
  - Inference tokens (`inf:{request_id}:tokens`, unit `tokens`) from `v4/inference/gateway.py` (`_record_inference_audit()`).
  - Ergo agent runs (`agent:{execution_id}:exec`) from `v4/agents/ergo_agent_runtime.py`.
- **Automated Storage & API Request Metering:** `metering_ledger.resource_type` supports generic resource types, while automatic per-request API / object-storage metering emitters are **NOT IMPLEMENTED**.
- **Tenant Reconciliation APIs (`LOCALLY VERIFIED`):** `GET /api/v1/usage/ledger` (filterable by `resource_type`) and `GET /api/v1/usage/reconciliation` enforce `organization_id` isolation (`403` on cross-org access) and compute `provider_cost_usd`, `customer_cost_usd`, and `margin_usd`.

---

## 2. Stripe Integration & Commercial Guardrails

- **Implementation (`SIMULATED` / `LOCALLY VERIFIED`):** `v4/api/routers/billing.py` (`/plans`, `/subscription`, `/usage-summary`, `/checkout`, `/portal`, `/subscribe`, `/webhooks/stripe`) and `v4/billing/stripe_integration.py` implement signature-verified webhooks, dynamic Stripe meter integration, and invoice-to-org resolution (`test_cto_hardening_regression.py`).
- **Frontend Fail-Closed Behavior:** `BillingPage.jsx` disables checkout/billing actions when Stripe is unconfigured (`44/44` contract suite & Playwright Journey F).
- **Live Payment Blocker (`REQUIRES EXTERNAL ACCESS`):** Live Stripe checkout/webhooks remain unverified until `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, and price IDs are tested in Stripe sandbox mode with owner approval.
