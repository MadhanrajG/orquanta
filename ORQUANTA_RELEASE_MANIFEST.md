# ORQUANTA RELEASE MANIFEST (Gate 1)

**Date:** 2026-12-05 · **Branch:** `main` · **HEAD:** `7b4177d`
**Remote:** origin = https://github.com/MadhanrajG/orquanta.git · **Upstream:** NONE (unpushed)
**Staged:** 0 · **Modified (tracked, pre-existing user work):** 60 · **Untracked (pre-existing):** 403

> This manifest accounts for the 7 local commits proposed for the release. It does NOT authorize push/tag/deploy.

## 1. Intended release commits (59fa59a..HEAD) — all belong

| Commit | Type | Files | Belongs? |
|--------|------|-------|----------|
| 4a60231 | fix | `v4/agents/master_orchestrator.py`, `v4/api/routers/goals.py` | YES — org_id defect |
| e48135c | test | `v4/tests/test_offline_agentic_acceptance.py` (new, 813 lines) | YES — optional-dep gating |
| 4e1d009 | chore | `.gitignore` | YES — tree hygiene |
| 5eefd60 | docs | `ORQUANTA_PROJECT_MASTER.md` | YES — authoritative status |
| f6c85f7 | fix | `v4/api/main.py`, `v4/frontend/{vite.config.js,src/App.jsx,public/_redirects}` | YES — `/app/` routing |
| 8ab7c85 | docs | `ORQUANTA_DEPLOYMENT_RUNBOOK.md`, `v4/scripts/smoke_credentials.py`, `ORQUANTA_EXECUTION_MASTER_LOG.md` | YES — ops + harness |
| 7b4177d | docs | `ORQUANTA_LAUNCH_READINESS_MATRIX.md`, `ORQUANTA_EXECUTION_MASTER_LOG.md` | YES — gate matrix |

**Net release diff:** 2 source files, 1 new test file, 1 new script, 4 config/doc files, 5 docs. No binaries, no DB files, no `.env`, no node_modules.

## 2. Secret / artifact scan (of the release commits)
- No `.env`, keys, certs, DB files, or large (>1MB) artifacts in any commit.
- One string `password = "OfflineFirstPassword123!"` at `v4/tests/test_offline_agentic_acceptance.py:48` — **benign test fixture** for ephemeral `accept_<uuid>@orquanta.local` users; not a real credential.
- `.gitignore` now excludes transient QA outputs, scratch `fix_*/patch_*` scripts, DBs, logs, env files.

## 3. Working tree NOT in the release (preserved, untouched)
- **60 modified tracked files** — pre-existing user edits (agents, routers, providers, tests, etc.). NOT staged, NOT committed. Belong to the user; excluded from this release boundary.
- **403 untracked files** — ~360 `ORQUANTA_*.md` historical reports (documentation sprawl) + ~40 under `v4/` (new test files, `gateway_db.py`, scratch). NOT staged. Recommend archiving/deleting separately with owner approval; excluded here.

## 4. Release boundary decision
- **Include:** the 7 commits above (HEAD 7b4177d).
- **Exclude:** all 60 modified + 403 untracked (user work; requires separate review).
- **Pre-condition to publish:** owner authorization to push `main` and open a PR; CI (`integration-tests.yml`) must run green on the pushed branch.

## 5. Reproduce the baseline
```bash
python -m pytest v4/tests -p no:cacheprovider -q -rs   # 849 pass / 37 skip / 0 fail
cd v4/frontend && npm ci && npm test && npm run build    # 9/9 pass; build OK
python -m alembic heads                                   # single head 010_billing_notebooks
```