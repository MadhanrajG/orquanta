"""
OrQuanta  -  Edge Security Header Verifier (D1)
===============================================
Asserts the required security headers on a running deployment (Cloudflare/Pages/
origin). Exit code 0 = all pass, 1 = one or more missing/incorrect. CI-friendly.

Usage:
  python -m v4.ops.verify_headers https://orquanta.com
  python -m v4.ops.verify_headers http://127.0.0.1:8000 --allow-missing-hsts
"""
from __future__ import annotations

import argparse
import sys
import urllib.request

# Required header -> predicate on the value (case-insensitive substring / exact).
REQUIRED = {
    "content-security-policy": lambda v: "default-src" in v.lower(),
    "x-frame-options": lambda v: v.strip().upper() in ("DENY", "SAMEORIGIN"),
    "x-content-type-options": lambda v: "nosniff" in v.lower(),
    "referrer-policy": lambda v: bool(v.strip()),
    "permissions-policy": lambda v: bool(v.strip()),
    "cross-origin-opener-policy": lambda v: "same-origin" in v.lower(),
}


def fetch_headers(url: str) -> dict:
    headers = {"User-Agent": "orquanta-verify/1.0"}
    try:
        req = urllib.request.Request(url, method="HEAD", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        # Some origins disallow HEAD (405/501) — retry with GET.
        if exc.code in (405, 501):
            req = urllib.request.Request(url, method="GET", headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp.read(1024)
                return {k.lower(): v for k, v in resp.headers.items()}
        raise


def verify(url: str, allow_missing_hsts: bool = False) -> int:
    try:
        headers = fetch_headers(url)
    except Exception as exc:
        print(f"FAIL: could not fetch {url}: {exc}")
        return 1

    failures = []
    for name, pred in REQUIRED.items():
        val = headers.get(name, "")
        if not val or not pred(val):
            failures.append(f"missing/invalid: {name}")

    hsts = headers.get("strict-transport-security", "")
    if url.startswith("https://") and not allow_missing_hsts:
        if "max-age=" not in hsts.lower():
            failures.append("missing/invalid: strict-transport-security")

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print(f"PASS: all required security headers present on {url}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify OrQuanta edge security headers")
    ap.add_argument("url")
    ap.add_argument("--allow-missing-hsts", action="store_true")
    args = ap.parse_args()
    return verify(args.url, args.allow_missing_hsts)


if __name__ == "__main__":
    sys.exit(main())