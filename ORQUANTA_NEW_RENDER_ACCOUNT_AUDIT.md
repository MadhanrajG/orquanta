# ORQUANTA — NEW RENDER ACCOUNT AUDIT

**Audit Date:** 2026-12-08T12:22+05:30 (`2026-12-08T06:52Z`)  
**Inspection Method:** Strictly read-only browser session inspection (`https://dashboard.render.com/`)  
**Status:** **VERIFIED IDENTITY & EMPTY WORKSPACE — SECURITY & BILLING GATES IDENTIFIED**

---

## 1. Account & Workspace Identity Verification

| Attribute | Observed Value | Status |
|---|---|---|
| **Account Email** | `orquanta.founder@gmail.com` | **Verified** |
| **Account Display Name** | `orquanta.founder` | Verified |
| **Render User ID** | `usr-dc9ne6t9el5s73f0c38g` | Verified |
| **Active Workspace Name** | `orquanta.founder's workspace` | **Verified** |
| **Workspace ID** | `tea-dc9ne6t9el5s73f0c32g` | Verified |
| **Workspace Count** | 1 (sole workspace on account) | Verified |

---

## 2. GitHub Credential & Repository Connectivity

| Attribute | Observed Value | Status |
|---|---|---|
| **Connected Git Credential** | `MadhanrajG` | **Verified** |
| **Target Repository** | `MadhanrajG / orquanta` (`https://github.com/MadhanrajG/orquanta`) | **Accessible** (listed under workspace repositories) |

---

## 3. Account Security & Access Governance Audit

| Security Control | Observed Status | Risk / Required Action |
|---|---|---|
| **Render 2FA / MFA** | **Disabled** | **P1 ACTION REQUIRED:** Founder must enable TOTP/passkey 2FA interactively under Render Account Settings before production credentials are stored. |
| **Render Account Password** | Not set (`Create Password` button shown) | Auth relies solely on federated/email login without a local backup password or MFA. |
| **Render API Keys** | None (`No provisioned API keys`) | Clean slate. A scoped Workspace API key will be needed in GitHub Secrets (`RENDER_API_KEY`) only after services are created and verified. |
| **CLI Tokens & SSH Keys** | None (`0` CLI tokens, `0` authorized SSH keys) | Clean slate. |
| **External Connections** | Only GitHub (`MadhanrajG`) | Least-privilege external app posture. |
| **Webhook Support** | Gated behind `PRO` plan | Render Deploy Webhooks unavailable on `Hobby` plan; GitHub Actions uses Render REST API (`POST /v1/services/{id}/deploys`) or Render Git auto-deploy. |

---

## 4. Plan Tier, Billing & Quotas

- **Current Plan:** `Hobby`
- **Payment Method:** **`No card on file.`**
- **Monthly Spend Limit:** `$0` (Starter free build limit: 500 free min/month)
- **Current Usage:** `0 / 25` services, `0 / 750` instance hours, `0 / 2` custom domains, `0 MB / 5 GB` bandwidth, `0 / 500` build min, `$0.00` credit balance.
- **Architectural Implication:** Without a payment card on file, Render **cannot** provision paid `Starter` (`$7/mo`) instances specified in [render.yaml](file:///c:/ai-gpu-cloud/render.yaml). Specifically:
  - A **Free Web Service (`$0/mo`)** and **Free Key Value / Redis (`$0/mo`, 25 MB, ephemeral)** can run on Hobby at `$0`.
  - **Render Background Workers (`orquanta-worker`, `orquanta-beat`) have no `$0` Free tier on Render** (minimum plan is `Starter` at `$7/mo` each). Running `orquanta-worker` and `orquanta-beat` on Render requires explicit founder approval and billing card setup.

---

## 5. Existing Resource Inventory in `orquanta.founder's workspace`

| Category | Count | Details |
|---|---|---|
| Web Services | `0` | None (`"You haven't created any services yet."`) |
| Background Workers | `0` | None |
| Cron Jobs / Private Services | `0` | None |
| PostgreSQL Databases | `0` | None |
| Redis / Key Value Services | `0` | None |
| Blueprint Instances | `0` | None |
| Environment Groups | `0` | None |
| Container Registry Credentials | `0` | None |
