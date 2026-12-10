# ORQUANTA — RENDER DEPLOYMENT VERIFICATION REPORT

**Updated:** 2026-12-08T12:22+05:30 (`2026-12-08T06:52Z`)  
**Verification Status:** **PRE-PROVISIONING PHASE — NEW RENDER DEPLOYMENT NOT YET EXECUTED**

---

## 1. Current Production & Staging Baseline

| Target | Verified URL / Ref | Observed HTTP / Check Result | Migration Status |
|---|---|---|---|
| **Production Frontend & Edge** | `https://orquanta.com/`, `https://orquanta.com/login` | `200 OK` (`/`) & `302 → /app/login` (verified on `main` @ `bb501820`) | Active on Cloudflare (`2dd90fe6473410b2605b5b177d606599`) |
| **Old Render Origin (Active)** | `https://orquanta-sg.onrender.com/api/health`, `/health/readiness` | `version: "1.0.0"`, `database: true`, **`redis: false`**, `/api/v1/pricing/capabilities` `404` | Old account origin kept live as baseline until cutover |
| **New Founder Render Origin** | `orquanta.founder@gmail.com` (`tea-dc9ne6t9el5s73f0c32g`) | **`0` services deployed yet** (`No card on file`, `2FA Disabled`) | **Awaiting Gate A founder approvals & secret configuration** |
| **Repo & CI Gates (`main`)** | `bb501820d5d586ea68d46b380e262c7dd91a3848` | `OrQuanta Core CI` (`47910761401`), `OrQuanta CI/CD` (`47910761416`), `Integration Tests PG16+Redis7` (`47910761460`) **PASSED** | Application code & tests verified ready |

---

## 2. Pending Cutover Verification Checklist (To Execute Once New Render Services Deploy)

- [ ] **Git Commit & Version Check:** Confirm deployed `/api/health` on new `.onrender.com` URL serves current `main` code (not `v1.0.0` legacy fallback) and `/api/v1/pricing/capabilities` returns `200 OK`.
- [ ] **PostgreSQL Connectivity & Migration Integrity:** Verify `/health/readiness` `database: true`, Alembic revision `015_user_email_verification`, and row counts against source DB (if migrated).
- [ ] **Redis & Revocation Verification:** Confirm Redis `PING` passes, `dependencies.redis.healthy: true`, `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false`, and token blacklist rejection (`401`) succeeds.
- [ ] **Celery Worker & Beat Verification:** Verify task dispatch to `orquanta.jobs`, Beat `orquanta.ops` heartbeat, and completion *(requires `Starter` plan worker/beat approval)*.
- [ ] **Auth & Frontend-Backend Smoke Test:** Verify registration/login/auth error handling & Playwright smoke against the new Render URL before proposing Cloudflare Worker `BACKEND_URL` cutover.
