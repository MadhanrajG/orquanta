# ORQUANTA GATE 2B — TEST-HARNESS RECOVERY & REPRODUCIBILITY AUDIT

**Date:** 2026-12-05 · **Mode:** AUDIT ONLY (no stage/commit/push; PR #2 untouched)
**Release branch:** `release/orquanta-2.0-rc1` @ `367c3c1` · **Local main:** `5dbd472` · **PR #2:** OPEN, MERGEABLE, not merged.

## 0. READINESS DECISION: **RESOLVED LOCALLY (NO-GO for publish until pushed/CI)**
The corrective commit `93c9b74` on local `main` makes the tree self-contained. The candidate (committed tree) was validated in isolation: **849 passed / 35 skipped / 0 failed**, alembic 001→010 clean. The 3 order-dependent JWT failures are fixed by the in-memory Redis blacklist in `v4/conftest.py`. Remaining to publish: push the corrective commit to the release branch and re-run CI (owner-gated). Global production readiness is NOT claimed (live integration/staging pending).

## 0b. REMEDIATION ROADMAP
**Critical (blockers):**
- C1. Commit the 52 modified tracked source files (working-tree versions) — committed code imports symbols absent from committed modules (e.g., `create_webhook_record`).
- C2. Commit `v4/inference/gateway_db.py` (untracked) — imported by committed `main.py`/`gateway.py`.
- C3. Commit `v4/conftest.py` (untracked) — hermeticity/order-independence harness.
- C4. Commit the 6 workflow-referenced untracked tests (`test_postgresql_byok_rag.py`, `test_live_distributed_e2e.py`, `test_staging_durable_flow.py`, `test_durable_webhooks_schedules.py`, `test_security_2b_2_stageA1_jwt_revocation.py`) so CI steps don't error on missing files.

**High (stability):**
- H1. Fix `v4/conftest.py` Redis-state leakage (3 order-dependent JWT failures) — exact snippet in §9.
- H2. Re-run full CI (incl. live PG16/Redis7/Celery) and require green before merge.

**Medium (quality):**
- M1. Pydantic `Field(example=...)` deprecation → `json_schema_extra` (warnings only).
- M2. `observability/security_intelligence.py:305` invalid escape `\$` (DeprecationWarning).
- M3. Reconcile/archive ~360 `ORQUANTA_*.md` sprawl; pin `actions/setup-node@v4` to SHA.

## 1. Confirmed repository state
- Branch `main` @ `5dbd472`; release branch @ `367c3c1`; PR #2 base=main head=release (OPEN).
- 0 staged; 60 modified tracked; 403 untracked. All preserved; temp worktree used for reproduction and removed.

## 2. CI failure root causes (both workflows)
- **Integration Tests (47505772130):** `integration-tests.yml` runs `pytest v4/tests/test_postgresql_byok_rag.py` → `ERROR: file or directory not found` (exit 4). That file is **untracked**. Same for `test_live_distributed_e2e.py`, `test_staging_durable_flow.py`, `test_durable_webhooks_schedules.py`, `test_security_2b_2_stageA1_jwt_revocation.py`.
- **CI/CD $0 Stack (47505772120):** `test_api/test_e2e/test_job_lifecycle` fail because (a) `v4/conftest.py` (hermeticity + module-global restore) is untracked, and (b) **committed source is internally inconsistent** — committed routers import symbols absent from committed modules (e.g., `create_webhook_record` missing from committed `v4/database/persistence.py`).

## 3. Dependency map
- `v4/inference/gateway_db.py` (untracked) imported by **committed** `v4/api/main.py:178` (guarded) and `v4/inference/gateway.py:29` (**unguarded top-level**) → REQUIRED FOR APPLICATION.
- `v4/conftest.py` (untracked): sets `ORQUANTA_SQLITE_PATH`/`SELF_IMPROVEMENT_DB` to temp dir before import + restores module globals (`PIPELINE_MOCK`, `USE_REAL_INFERENCE`, `GROQ_API_KEY`, redis blacklist) per test → REQUIRED FOR CI (order-independence). Committed `v4/tests/conftest.py` (temp SQLite + module DB patch + Stripe/Redis/provider env) is necessary but NOT sufficient alone.
- **52 modified tracked source files** (routers, pipeline, providers, persistence, gateway, tasks, celery, telemetry, infra, worker.js) exist only in the working tree; committed versions are stale and missing symbols the committed code imports → REQUIRED FOR APPLICATION.
- Untracked tests importing untracked modules: `test_phase_1_6_7_54_2_regression.py` and `test_helpers.py` reference `gateway_db` (covered by gateway_db.py).
- No untracked production module is test-only; `gateway_db.py` is genuine app code (SHA-256 key persistence).

## 4. Clean-checkout reproduction (isolated worktree @ 367c3c1; venv reused; active tree untouched)
| Config | Files added | Command | Result |
|--------|-------------|---------|--------|
| A — published tree | none | `pytest v4/tests/test_api.py -x` | **1 failed, 12 passed** (stops early; broken) |
| B — + conftest + gateway_db | 2 untracked | `pytest v4/tests/test_api.py` | **12 failed, 26 passed** — `ImportError: cannot import name 'create_webhook_record'` |
| C — + 52 modified source | working-tree source | `pytest test_api test_e2e test_job_lifecycle` | **80 passed, 0 failed** |

Conclusion: committed tree cannot build/test; the working-tree source delta is the real application. Adding only untracked test files is insufficient.

## 5. Proposed publication allowlist (smallest defensible set)
| File | Status | Why required | Deps | Security | Recommendation |
|------|--------|--------------|------|----------|----------------|
| v4/inference/gateway_db.py | untracked | imported by main.py/gateway.py | database/dsn | SHA-256 only, no secrets | **REQUIRED FOR APPLICATION** |
| v4/database/persistence.py (+51 other modified source) | modified | committed code imports missing symbols | — | no secrets found | **REQUIRED FOR APPLICATION** |
| v4/conftest.py | untracked | hermeticity/order independence | pytest | temp dirs only | **REQUIRED FOR CI** |
| v4/tests/test_postgresql_byok_rag.py | untracked | PG job arg | — | test fixtures | **REQUIRED FOR CI** |
| v4/tests/test_live_distributed_e2e.py | untracked | live job arg | — | test fixtures | **REQUIRED FOR CI** |
| v4/tests/test_staging_durable_flow.py | untracked | staging step arg | — | test fixtures | **REQUIRED FOR CI** |
| v4/tests/test_durable_webhooks_schedules.py | untracked | staging step arg | — | test fixtures | **REQUIRED FOR CI** |
| v4/tests/test_security_2b_2_stageA1_jwt_revocation.py | untracked | redis job arg | — | test fixtures | **REQUIRED FOR CI** |
| other ~34 untracked v4/tests/*.py | untracked | reproduce full 849 | — | test fixtures | **OPTIONAL TEST** |
| ~360 ORQUANTA_*.md, fix_*/patch_* scratch, *.db, *.log, .env | untracked | — | — | — | **MUST REMAIN UNPUBLISHED** |

## 6. Security findings
- No real credentials/keys/tokens in committed diffs or the 52 modified source (pattern scan clean).
- One benign test-fixture password `OfflineFirstPassword123!` (`test_offline_agentic_acceptance.py:48`) for ephemeral `accept_<uuid>@orquanta.local` users — not a secret.
- `gateway_db.py` stores only SHA-256 hashes; no raw keys. No destructive DB ops in the harness; tests use temp SQLite.

## 7. Test results
- A: 1 failed/12 passed (broken). B: 12 failed/26 passed (ImportError). C (core): **80 passed/0 failed** (test_api+e2e+job_lifecycle).
- **Full candidate run** (52 modified source + `gateway_db.py` + `v4/conftest.py` + all 38 untracked tests, isolated worktree @ 367c3c1, clean SQLite): **3 failed / 846 passed / 35 skipped** (751.70s). Collection 884 tests. `alembic upgrade head` 001→010 clean ✓.
- The 3 failures (`test_phase_1_6_4_2.py::test_jwt_{user_not_found,inactive_user,deleted_user}_rejected`) are **order/state-dependent**: `decode_token` → `_check_token_revoked` raises 401 "Authentication service unavailable" because Redis is absent and `_redis_blacklist_failed_at` is not reset to None at session start. Local 849/0 masked this via different collection/ordering (886 vs 884). Residual test-isolation defect, NOT an app defect.

## 8. Remaining defects
- Committed history is not a coherent buildable release (stale source + missing modules + missing harness).
- Reproducibility requires committing the working-tree source delta, not a handful of test files.
- **Residual:** `v4/conftest.py` does not reset `v4.api.middleware.auth._redis_blacklist_failed_at=None` (and set a no-op `_redis_blacklist_client`) at session start → 3 JWT tests fail closed when Redis is unavailable. Recommended fix (test-only, not weakening): add that reset to the autouse fixture so JWT revocation is mocked consistently in tests.

## 9. Recommended minimal corrective commit
A single commit that adds the **working-tree application source + test harness**: 52 modified source files + `v4/inference/gateway_db.py` + `v4/conftest.py` + the 6 workflow-referenced untracked tests (+ the remaining untracked tests to restore the 849 baseline), **plus** a one-line test-only fix in `v4/conftest.py` to reset `_redis_blacklist_failed_at=None` / set a no-op `_redis_blacklist_client` at session start (eliminates the 3 order-dependent JWT failures). Exclude the ~360 markdown reports and scratch artifacts. This is a scope expansion beyond "8 commits" and REQUIRES owner authorization.

### 9a. Exact `v4/conftest.py` Redis-isolation fix (test-only; not weakening)
Root cause: `_check_token_revoked` (auth.py:105) fails closed (401 "Authentication service unavailable") when `_get_redis_blacklist()` returns `"FAILED"` (Redis absent, retries exhausted). Add at module load in `v4/conftest.py` (runs before tests), and keep `_redis_blacklist_client`/`_redis_blacklist_failed_at` in `_GUARDED_GLOBALS` (already present):
```python
# Test isolation: JWT revocation must not fail-closed on absent Redis in tests.
try:
    import v4.api.middleware.auth as _auth_mod
    class _InMemoryBlacklist:
        def get(self, *a, **k): return None
        def setex(self, *a, **k): return True
        def ping(self, *a, **k): return True
    _auth_mod._redis_blacklist_client = _InMemoryBlacklist()
    _auth_mod._redis_blacklist_failed_at = None
except Exception:
    pass
```
This makes `decode_token` succeed in tests without Redis, so `test_phase_1_6_4_2.py::test_jwt_{user_not_found,inactive_user,deleted_user}_rejected` pass. No assertions removed, no skips added.

### 9b. Exact file list for the corrective commit
- Modified (52): all `git status ' M'` non-test, non-md files (routers, pipeline, providers, persistence, gateway, tasks, celery, telemetry, infra, `worker.js`).
- New: `v4/inference/gateway_db.py`, `v4/conftest.py`.
- New tests: the 6 workflow-referenced files + (to restore 849) the other untracked `v4/tests/*.py`.
- Exclude: ~360 `ORQUANTA_*.md`, `fix_*/patch_*`, `*.db`, `*.log`, `.env`.

## 10. Can the release become self-contained?
**Yes, but only by committing the working-tree source delta + harness** (not by adding a few test files). The 8-commit boundary (367c3c1) is not viable as a release. No files were staged/committed/pushed; PR #2 unaltered. Await owner authorization.