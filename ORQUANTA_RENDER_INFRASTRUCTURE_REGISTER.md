# ORQUANTA — OLD VS NEW RENDER INFRASTRUCTURE REGISTER

**Updated:** 2026-12-08T12:22+05:30 (`2026-12-08T06:52Z`)  
**Migration Phase:** Phase 1 Read-Only Discovery Complete; Pre-Provisioning Approval Pending

---

## 1. Old vs. New Render Account Comparison

| Dimension | Old Render Account (To Be Retired After Cutover) | New Founder Render Account (Authoritative Target) |
|---|---|---|
| **Account Email** | Legacy non-founder account (session not used) | `orquanta.founder@gmail.com` (`usr-dc9ne6t9el5s73f0c38g`) |
| **Workspace** | Legacy workspace | `orquanta.founder's workspace` (`tea-dc9ne6t9el5s73f0c32g`) |
| **MFA / 2FA** | Unverified | **Disabled** (Founder action required to enable) |
| **Plan / Card on File** | Legacy plan | `Hobby` (`No card on file`, `$0` monthly spend limit) |
| **GitHub Connection** | Legacy webhook / repo connection | `MadhanrajG` (`MadhanrajG/orquanta` accessible) |
| **Active CI Secret** | `RENDER_API_KEY` + `RENDER_SERVICE_ID` (`2026-04-30`) | Not yet generated (awaiting service creation + founder key) |

---

## 2. Resource Mapping Matrix (Old vs. Target New Architecture)

| Component | Old Account Resource | Observed Old Status | New Account Resource (`tea-dc9ne6t9el5s73f0c32g`) | Planned Config / Status |
|---|---|---|---|---|
| **API Web Service (`orquanta`)** | `orquanta-sg.onrender.com` (and legacy ID `srv-d7oscspj2pic73db5vo0` / broken `orquanta.onrender.com`) | Stuck on `v1.0.0`, `redis: false`, `database: true` | **Not yet created (`0` services)** | Docker (`./Dockerfile`), Region `singapore`, Health `/api/health`, `ENV=production`, `USE_REAL_PROVIDERS=false`, `USE_REAL_INFERENCE=false`. **Plan gate:** Free (`$0`, sleeps after 15m) vs `Starter` (`$7/mo`, requires card). |
| **PostgreSQL Database (`orquanta-db`)** | External Neon DB (`NEON_DATABASE_URL` likely) and/or expired `dpg-d79bpo14tr6s73cqtit0-a` | `orquanta-sg` reports `database: true`, `total_jobs: 0`; `orquanta.onrender.com` fails DNS | **Not yet created (`0` DBs)** | **Preferred:** Verify and connect persistent `NEON_DATABASE_URL` (zero data loss, `$0`) OR create Render Free Postgres (`expires after 30 days`) after DB data check. |
| **Redis / Key Value (`orquanta-redis`)** | None attached (`redis: false` on both old services) | Unavailable (`redis: false`) | **Not yet created (`0` Key Value stores)** | Render Key Value `Free` (`$0`, `singapore` region, internal `redis://red-xxx:6379`) or `Starter`. Requires `CELERY_RESULT_BACKEND` check because Render URL omits `/0`. |
| **Celery Worker (`orquanta-worker`)** | None active | Unavailable | **Not yet created (`0` workers)** | Start cmd: `celery -A v4.execution.celery_app worker --loglevel=info --concurrency=2 -Q orquanta.jobs,orquanta.ops`. **No Free tier on Render** — requires `Starter` (`$7/mo`) + card. |
| **Celery Beat (`orquanta-beat`)** | None active | Unavailable | **Not yet created (`0` workers)** | Start cmd: `celery -A v4.execution.celery_app beat --loglevel=info`. **No Free tier on Render** — requires `Starter` (`$7/mo`) + card. |
| **Cloudflare Worker (`orquanta-proxy`)** | `BACKEND_URL = "https://orquanta-sg.onrender.com"` | Live at `https://orquanta.com` (`200 OK`) | Shared Cloudflare Account (`2dd90fe6473410b2605b5b177d606599`) | **UNCHANGED UNTIL APPROVED Cutover:** Keep pointing at old origin until new Render service is independently validated. |
| **Cloudflare Pages (`orquanta-app`)** | Proxied at `https://orquanta.com/app/*` | Live on `bb501820` (`VITE_API_BASE_URL=https://orquanta.com`) | Shared Cloudflare Pages | Unchanged (`https://orquanta.com/app/*` remains compatible with any Render origin behind Worker). |

---

## 3. Environment Variables Assessment Matrix (Key Names Only — Zero Values)

Based on [v4/startup_validator.py](file:///c:/ai-gpu-cloud/v4/startup_validator.py#L340-L373), [v4/api/main.py](file:///c:/ai-gpu-cloud/v4/api/main.py#L82), and [render.yaml](file:///c:/ai-gpu-cloud/render.yaml):

| Env Var Key | Required by App? | Target Setting Strategy | Status in New Account |
|---|---|---|---|
| `DATABASE_URL` | **Yes (Fail-Closed PG)** | Connect verified persistent PostgreSQL (Neon or migrated Render PG) | Pending DB audit/decision |
| `REDIS_URL` | **Yes (Fail-Closed Auth + Queue)** | Auto-wired from new Render Key Value `connectionString` | Pending Key Value creation |
| `CELERY_RESULT_BACKEND` | Recommended (`celery_app.py`) | Set cleanly alongside `REDIS_URL` (`redis://red-xxx:6379` when URL lacks `/0`) | Pending Key Value creation |
| `JWT_SECRET_KEY` | **Yes (≥32 bytes)** | Transfer from old account if existing users/tokens active, or generate new on founder approval | Pending founder secret input |
| `ORQUANTA_ENCRYPTION_KEY` | **Yes (44-char Fernet key)** | **Must match old key if existing BYOK rows exist**; otherwise generate new on founder approval | Pending founder secret input |
| `AUDIT_HMAC_KEY` | Yes (≥32 chars integrity) | Transfer or generate on approval | Pending founder secret input |
| `API_KEY_SALT` | Yes (≥32 chars API key hashing) | **Must match old salt if existing `sk-orq-...` keys exist**; otherwise generate new on approval | Pending founder secret input |
| `SECRET_KEY` | Yes (session/OAuth signing) | Transfer or generate on approval | Pending founder secret input |
| `ADMIN_EMAIL` | Recommended (`admin@orquanta.ai` / founder email) | Set non-secret email | Ready to set |
| `ADMIN_PASSWORD` | Optional (`main.py:320` skips if unset; ≥12 chars if set) | Only set if bootstrapping an initial admin account | Pending founder decision |
| `ENV` / `ENVIRONMENT` | Yes (`production`) | Set `production` | Ready to set |
| `APP_URL` | Yes | `https://orquanta.com` | Ready to set |
| `CORS_ORIGINS` | **Yes (Note: code reads `CORS_ORIGINS`, not `CORS_ALLOWED_ORIGINS`)** | `https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev` | Ready to set |
| `DEMO_MODE` / `ORQUANTA_DEMO_MODE` | **Yes (`false`)** | `"false"` | Ready to set |
| `REQUIRE_DURABLE_QUEUE` | **Yes (`true`)** | `"true"` | Ready to set |
| `ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK` | **Yes (`false`)** | `"false"` | Ready to set |
| `ORQUANTA_LOCAL_IN_MEMORY_REVOCATION` | **Yes (`false`)** | `"false"` | Ready to set |
| `USE_REAL_PROVIDERS` / `USE_REAL_INFERENCE` | **Yes (`false` / `false`)** | `"false"` / `"false"` (per Public Beta authorization) | Ready to set |
| `RUN_MIGRATIONS` | Web=`true`, Worker/Beat=`false` | Web runs Alembic `001`–`015` on boot (`Dockerfile`) | Ready to set |
| `SENDGRID_API_KEY` / `SMTP_*` / `STRIPE_*` / LLM Keys | Optional for Public Beta | Leave unset unless founder supplies & authorizes | External / Optional |
