# ORQUANTA 2.0 — AUTHENTICATION LIVE READINESS AUDIT

**Timestamp:** `2026-12-10T07:08Z`  
**Scope:** End-to-end trace across Browser -> API Client -> Router -> Auth Middleware -> DB/Redis -> Protected Routes

## 1. Control Verification Matrix
| Flow | Implementation Verified | Automated Tests Verified | Live Production (`orquanta.com` / `orquanta-sg`) |
|---|---|---|---|
| **Registration & Email Validation** | `RegisterRequest.normalise_email` regex + `bcrypt` hash + org assignment ([schemas.py](file:///c:/ai-gpu-cloud/v4/api/models/schemas.py), [main.py](file:///c:/ai-gpu-cloud/v4/api/main.py)) | `test_register_rejects_malformed_email_and_validates_verification_gate` (`422` bad email, `verification_required` token gating) | Legacy `orquanta-sg` runs `v1.0.0` (2.0 auth fixes pending cutover) |
| **Email Verification & Resend** | `REQUIRE_EMAIL_VERIFICATION` withholding + idempotent `_apply_email_verification` + `VerifyEmailPage` resend UI ([App.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/App.jsx)) | `test_auth_lifecycle_hardening.py` + `test_launch_hardening.py` + `test_auth_ux_browser.py` | **Email delivery NOT operational live** without `SMTP_*` / `SENDGRID_API_KEY` (`channel: "none"`) |
| **Login, Disabled & Unverified Reject** | Normalized email, `422` empty creds, `403` disabled user (`is_active=False`), `403 EMAIL_NOT_VERIFIED`, `record_last_login()` | `test_disabled_account_rejected_at_login_and_oauth` + `test_inactive_user_denied` | Verified `404` on `/api/v1/auth/me` on legacy `orquanta-sg` |
| **Password Recovery (`/forgot-password`, `/reset-password`)** | Anti-enumeration message + `rate_limit_dependency` + [ForgotPasswordPage.jsx](file:///c:/ai-gpu-cloud/v4/frontend/src/pages/ForgotPasswordPage.jsx) `30s` timeout + `extractApiError` | `app_contracts.test.mjs` + `test_auth_ux_browser.py` | Reset email dispatch **not operational** without SMTP/SendGrid |
| **OAuth Callback & Cookies** | `is_active` enforcement + `org_id`/`role` JWT claims ([oauth.py](file:///c:/ai-gpu-cloud/v4/api/routers/oauth.py)), `60s HttpOnly; SameSite=Strict` nonce cookie, [worker.js](file:///c:/ai-gpu-cloud/worker.js) `Access-Control-Allow-Credentials: true` | `test_oauth_user_token_includes_org_id` + `test_oidc_sso.py` | Unconfigured without `GOOGLE_CLIENT_ID` / `GITHUB_CLIENT_ID` |
| **Token Storage, Expiry, Logout & Tenant Isolation** | `15m` HS256 JWT (`iss`, `aud`, `jti`, `ver="2"`), stateless Bearer `get_current_user()`, `async logout()` awaits `POST /auth/logout` blacklist | `test_bearer_login_updates_last_login_and_logout_revokes_statelessly`, `test_job_tenant_isolation.py`, CI `Redis 7` (`35 passed, 0 skipped`) | Requires Redis 7 on Render (`orquanta-sg` currently `redis: false`) |
| **Customer TOTP MFA** | Distinguishable from founder Render MFA | — | **Not Implemented** for OrQuanta end-user accounts |
