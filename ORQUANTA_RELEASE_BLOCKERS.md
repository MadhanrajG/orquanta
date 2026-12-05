# ORQUANTA RELEASE BLOCKERS (Gate 1)

**Date:** 2026-12-05 · **HEAD:** `7b4177d` (unpushed) · **Verdict:** NOT PRODUCTION READY

## A. External / owner-gated blockers (cannot be cleared locally)

| ID | Blocker | Impact | Unblock action (owner) |
|----|---------|--------|------------------------|
| B1 | `main` has no upstream; nothing pushed | CI never runs; no release boundary on remote | Authorize `git push -u origin main` + PR |
| B2 | Docker unavailable on this host | PostgreSQL16/Redis7/Celery integration UNVERIFIED (37 skips) | Run `integration-tests.yml` in GitHub Actions (services provided) |
| B3 | No sandbox credentials | Stripe/RunPod/LLM/Bedrock IMPLEMENTED NOT VERIFIED | Provide creds via env/secret store; run `python -m v4.scripts.smoke_credentials` |
| B4 | No staging deploy access | `/app/` routing + edge E2E + browser acceptance UNVERIFIED | Authorize staging deploy (Cloudflare Pages+Worker, Render) |
| B5 | Playwright not installed | Browser E2E journeys BLOCKED | Install Playwright in CI; enable `test_browser_journeys_e2e.py` |
| B6 | Commercial/legal docs unfinished | Pricing/ToS/privacy/support readiness BLOCKED | Owner/legal to finalize |
| B7 | No signed RC tag | No release artifact boundary | Authorize tag after B1–B4 green |

## B. Working-tree hygiene (not release blockers, but must be resolved before a clean release)
- 60 modified tracked + 403 untracked files are pre-existing user work, excluded from the release boundary (see MANIFEST §3). They must be reviewed/committed/archived separately by the owner. Do NOT `git add -A`.

## C. CI readiness notes (no safe local defect found)
- `.github/workflows/integration-tests.yml` (6 jobs) is structurally sound; the 4 previously-failing optional-dep tests now SKIP, so `local-regression` should pass on the pushed branch.
- Recommendation (not applied — needs exact SHA, not guessable): pin `actions/setup-node@v4` (line ~230) to a commit SHA for supply-chain parity with `actions/checkout`.

## D. Verified-locally (NOT blockers)
- Backend 849 pass / 0 fail; security 187 pass; billing/agents 135 pass; frontend 9/9; build OK; single alembic head 010; `/health` 200; secret scan clean (one benign test-fixture password).

**Definition of done for Gate 1:** release boundary identified (7 commits) ✓; CI ready to run ✓; integration/staging blockers documented ✓. Global production readiness NOT claimed.