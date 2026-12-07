"""
OrQuanta  -  Aggregated Security Scan (A2)
==========================================
Runs the available scanners and prints a unified pass/fail summary. Exit code 0
only if no HIGH/CRITICAL findings. Tools that are not installed are reported as
SKIPPED (not failed) so the script is portable across dev/CI images.

Scanners:
  * bandit      - Python SAST           (pip install bandit)
  * pip-audit   - Python dependency CVEs (pip install pip-audit)
  * npm audit   - JS dependency CVEs     (node + npm)

Usage:
  python -m v4.ops.security_scan
  python -m v4.ops.security_scan --json   # machine-readable summary
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys

TARGET = "v4"


def _run(cmd: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as exc:
        return 127, str(exc)


def scan_bandit() -> dict:
    if shutil.which("bandit") is None:
        return {"tool": "bandit", "status": "skipped", "reason": "not installed"}
    # Gate on HIGH severity only (matches the release DoD "0 High Bandit").
    code, _ = _run(["bandit", "-r", TARGET, "-x", "v4/frontend/node_modules,v4/tests,v4/.venv", "-lll", "-q"])
    return {"tool": "bandit", "status": "pass" if code == 0 else "fail", "exit": code}


def scan_pip_audit() -> dict:
    if shutil.which("pip-audit") is None:
        return {"tool": "pip-audit", "status": "skipped", "reason": "not installed"}
    # Scan the production image requirements only (dev-only CVEs are tracked separately).
    import os
    if not os.path.exists("requirements_deploy.txt"):
        return {"tool": "pip-audit", "status": "skipped", "reason": "requirements_deploy.txt absent"}
    # Accepted, documented exceptions (no upstream fix available; tracked as risk):
    #   paramiko 3.5.0 - PYSEC-2026-2858 (no fixed release published)
    IGNORE = ["--ignore-vuln", "PYSEC-2026-2858"]
    code, _ = _run(["pip-audit", "-r", "requirements_deploy.txt", *IGNORE])
    return {"tool": "pip-audit", "status": "pass" if code == 0 else "fail", "exit": code, "ignored": ["PYSEC-2026-2858"]}


def scan_npm() -> dict:
    import os
    npm = shutil.which("npm")
    if npm is None:
        return {"tool": "npm audit", "status": "skipped", "reason": "npm not installed"}
    if not os.path.exists("v4/frontend/package-lock.json"):
        return {"tool": "npm audit", "status": "skipped", "reason": "v4/frontend/package-lock.json absent"}
    # On Windows shutil.which returns npm.CMD; run the resolved path directly.
    code, _ = _run([npm, "--prefix", "v4/frontend", "audit", "--omit=dev", "--audit-level=high"])
    return {"tool": "npm audit", "status": "pass" if code == 0 else "fail", "exit": code}


def main() -> int:
    ap = argparse.ArgumentParser(description="OrQuanta aggregated security scan")
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Treat SKIPPED scanners as failures (prevents silent pass when a tool is missing).",
    )
    ap.add_argument(
        "--require",
        action="append",
        default=[],
        metavar="TOOL",
        help="Require a specific scanner to run (bandit|pip-audit|npm). Repeatable.",
    )
    args = ap.parse_args()

    results = [scan_bandit(), scan_pip_audit(), scan_npm()]
    by_tool = {r["tool"]: r for r in results}

    failed = [r for r in results if r["status"] == "fail"]

    # Missing-tool handling: --require names tools that must not be skipped, and
    # --strict promotes every skip to a failure. This closes the "silent pass"
    # gap where an uninstalled scanner would otherwise report the run as green.
    missing_required = [
        t for t in args.require
        if by_tool.get(t, {}).get("status") != "pass"
    ]
    strict_skips = [r for r in results if r["status"] == "skipped"] if args.strict else []

    ok = not failed and not missing_required and not strict_skips

    if args.json:
        print(json.dumps({
            "ok": ok,
            "strict": args.strict,
            "required": args.require,
            "missing_required": missing_required,
            "results": results,
        }, indent=2))
    else:
        for r in results:
            mark = {"pass": "PASS", "fail": "FAIL", "skipped": "SKIP"}[r["status"]]
            extra = r.get("reason", f"exit={r.get('exit')}")
            print(f"[{mark}] {r['tool']}: {extra}")
        if missing_required:
            print("MISSING REQUIRED:", ", ".join(missing_required))
        if strict_skips and not missing_required:
            print("STRICT: skipped scanners treated as failures:", ", ".join(r["tool"] for r in strict_skips))
        print("RESULT:", "FAIL" if not ok else "PASS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())