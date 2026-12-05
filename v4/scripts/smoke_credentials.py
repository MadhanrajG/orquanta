"""Credentialed smoke test harness (READ-ONLY).

Verifies that supplied sandbox credentials can reach each provider's *read-only*
endpoints. It NEVER provisions GPUs, creates charges, or mutates remote state.

Credentials are read from environment variables only (never from argv/chat):
  STRIPE_SECRET_KEY   -> GET https://api.stripe.com/v1/balance
  RUNPOD_API_KEY      -> GET https://api.runpod.io/v1/user
  OPENAI_API_KEY      -> GET https://api.openai.com/v1/models
  GROQ_API_KEY        -> GET https://api.groq.com/openai/v1/models

Each check is independent. Missing creds => SKIP (not failure). Network/HTTP
errors => FAIL for that provider only. Exit code is 0 if no *configured* check
fails, so this is safe to wire into CI as an optional, credential-gated job.

Usage:
  python -m v4.scripts.smoke_credentials
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

_TIMEOUT = 15


def _get(url: str, headers: dict[str, str]) -> tuple[int, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return resp.status, resp.read(2048).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # non-2xx still proves reachability/auth
        return exc.code, str(exc.reason)
    except Exception as exc:  # network failure
        return 0, str(exc)


def _check(name: str, env_key: str, url: str, auth: str, ok_codes: set[int]) -> dict:
    key = os.getenv(env_key)
    if not key:
        return {"provider": name, "status": "SKIP", "detail": f"{env_key} not set"}
    code, body = _get(url, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    status = "VERIFIED" if code in ok_codes else "FAIL"
    return {"provider": name, "status": status, "http": code, "detail": body[:200]}


def main() -> int:
    results = [
        _check("stripe", "STRIPE_SECRET_KEY", "https://api.stripe.com/v1/balance",
               "Bearer", {200}),
        _check("runpod", "RUNPOD_API_KEY", "https://api.runpod.io/v1/user",
               "Bearer", {200}),
        _check("openai", "OPENAI_API_KEY", "https://api.openai.com/v1/models",
               "Bearer", {200}),
        _check("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1/models",
               "Bearer", {200}),
    ]
    print(json.dumps(results, indent=2))
    configured_fail = any(r["status"] == "FAIL" for r in results)
    verified = sum(r["status"] == "VERIFIED" for r in results)
    skipped = sum(r["status"] == "SKIP" for r in results)
    print(f"\nSUMMARY: verified={verified} skipped={skipped} failed={sum(r['status']=='FAIL' for r in results)}")
    return 1 if configured_fail else 0


if __name__ == "__main__":
    sys.exit(main())