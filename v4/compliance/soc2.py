"""OrQuanta — SOC 2 control scaffolding (evidence-based, fail-closed).

Maps implemented engineering controls to the AICPA Trust Services Criteria
(security, availability, processing integrity, confidentiality, privacy) and
reports a verdict per control with the concrete evidence used.

Design rules:
  * A control is PASS only when its evidence check returns True.
  * Missing / unverifiable evidence is NOT_IMPLEMENTED (fail-closed) — never a
    silent pass and never a fabricated pass.
  * Env checks assert *presence* of a secret, never its value.

Usage:
    python -m v4.compliance.soc2            # human summary
    python -m v4.compliance.soc2 --json      # machine-readable
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Callable

# Repository root (…/v4/compliance/soc2.py -> repo root is three levels up).
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _p(*parts: str) -> str:
    return os.path.join(_ROOT, *parts)


def _exists(*parts: str) -> bool:
    return os.path.isfile(_p(*parts))


def _env_present(name: str) -> bool:
    v = os.getenv(name)
    return bool(v and v.strip())


@dataclass
class Control:
    id: str
    title: str
    tsc: str
    description: str
    check: Callable[[], tuple[bool, str]]

    def evaluate(self) -> dict:
        try:
            ok, evidence = self.check()
        except Exception as exc:  # fail-closed on any check error
            ok, evidence = False, f"check error: {exc}"
        return {
            "id": self.id,
            "title": self.title,
            "tsc": self.tsc,
            "status": "pass" if ok else "not_implemented",
            "evidence": evidence,
        }


# ─── Individual control checks (each returns (ok, evidence)) ─────────────────

def _c_encryption_at_rest() -> tuple[bool, str]:
    key = _env_present("ORQUANTA_ENCRYPTION_KEY")
    code = _exists("v4", "startup_validator.py")
    ok = key and code
    return ok, f"ORQUANTA_ENCRYPTION_KEY present={key}; startup_validator enforces={code}"


def _c_audit_integrity() -> tuple[bool, str]:
    hmac = _env_present("AUDIT_HMAC_KEY")
    router = _exists("v4", "api", "routers", "audit.py")
    ok = hmac and router
    return ok, f"AUDIT_HMAC_KEY present={hmac}; audit router={router}"


def _c_access_control() -> tuple[bool, str]:
    jwt = _env_present("JWT_SECRET_KEY")
    mw = _exists("v4", "api", "middleware", "auth.py")
    ok = jwt and mw
    return ok, f"JWT_SECRET_KEY present={jwt}; auth middleware={mw}"


def _c_change_management() -> tuple[bool, str]:
    scan = _exists("v4", "ops", "security_scan.py")
    strict = False
    if scan:
        try:
            with open(_p("v4", "ops", "security_scan.py"), encoding="utf-8") as fh:
                strict = "--strict" in fh.read()
        except OSError:
            strict = False
    ok = scan and strict
    return ok, f"security_scan.py={scan}; strict-mode gate={strict}"


def _c_backup_recovery() -> tuple[bool, str]:
    backup = _exists("v4", "ops", "backup.py")
    restore = _exists("v4", "ops", "restore.py")
    runbook = _exists("docs", "DB_BACKUP_RESTORE_RUNBOOK.md")
    ok = backup and restore and runbook
    return ok, f"backup={backup}; restore={restore}; runbook={runbook}"


def _c_monitoring() -> tuple[bool, str]:
    telemetry = _exists("v4", "observability", "telemetry.py")
    sentry = _exists("v4", "observability", "sentry.py")
    ok = telemetry and sentry
    return ok, f"telemetry={telemetry}; sentry={sentry}"


def _c_privacy_rights() -> tuple[bool, str]:
    privacy = _exists("v4", "api", "routers", "privacy.py")
    ok = privacy
    return ok, f"privacy router (data-subject rights)={privacy}"


def _c_availability() -> tuple[bool, str]:
    main_py = _exists("v4", "api", "main.py")
    health = False
    if main_py:
        try:
            with open(_p("v4", "api", "main.py"), encoding="utf-8") as fh:
                health = "/api/health" in fh.read()
        except OSError:
            health = False
    ok = main_py and health
    return ok, f"main.py={main_py}; /api/health endpoint={health}"


def _c_dependency_vuln_mgmt() -> tuple[bool, str]:
    reqs = _exists("requirements_deploy.txt")
    scan = _exists("v4", "ops", "security_scan.py")
    pip_audit = False
    if scan:
        try:
            with open(_p("v4", "ops", "security_scan.py"), encoding="utf-8") as fh:
                pip_audit = "pip-audit" in fh.read()
        except OSError:
            pip_audit = False
    ok = reqs and scan and pip_audit
    return ok, f"requirements_deploy.txt={reqs}; pip-audit gate={pip_audit}"


def _c_edge_transport_security() -> tuple[bool, str]:
    verifier = _exists("v4", "ops", "verify_headers.py")
    ok = verifier
    return ok, f"edge security-header verifier={verifier}"


def _c_secret_detection() -> tuple[bool, str]:
    scanner = _exists("v4", "security", "secret_scan.py")
    non_silent = False
    if scanner:
        try:
            with open(_p("v4", "security", "secret_scan.py"), encoding="utf-8") as fh:
                non_silent = "return 1" in fh.read()
        except OSError:
            non_silent = False
    ok = scanner and non_silent
    return ok, f"secret_scan.py={scanner}; non-silent (exit 1 on findings)={non_silent}"


def _c_abuse_prevention() -> tuple[bool, str]:
    limiter = _exists("v4", "api", "middleware", "rate_limit.py")
    # Applied = rate_limit_dependency is used as a route dependency anywhere
    # under api/ (routers), not just declared in the middleware module.
    applied_in: list[str] = []
    api_root = _p("v4", "api")
    for dirpath, _dirs, files in os.walk(api_root):
        for fn in files:
            if not fn.endswith(".py") or fn == "rate_limit.py":
                continue
            fp = os.path.join(dirpath, fn)
            try:
                with open(fp, encoding="utf-8") as fh:
                    if "Depends(rate_limit_dependency)" in fh.read():
                        applied_in.append(os.path.relpath(fp, _ROOT).replace("\\", "/"))
            except OSError:
                continue
    ok = limiter and bool(applied_in)
    return ok, (f"rate_limit.py={limiter}; applied in {len(applied_in)} router(s)"
                f"{': ' + ', '.join(sorted(applied_in)) if applied_in else ''}")


CONTROLS: list[Control] = [
    Control("CC6.1", "Logical access is restricted", "security",
            "Authentication/authorization middleware and signed sessions.", _c_access_control),
    Control("CC6.7", "Data in transit is protected", "confidentiality",
            "Edge security-header verification (HSTS/CSP/etc.).", _c_edge_transport_security),
    Control("CC6.8", "Encryption at rest for secrets", "confidentiality",
            "Fernet master key enforced fail-closed at startup.", _c_encryption_at_rest),
    Control("CC7.2", "System monitoring & alerting", "availability",
            "OpenTelemetry + Sentry error/metric pipelines.", _c_monitoring),
    Control("CC7.3", "Change management / SAST gate", "security",
            "Aggregated security scan with non-silent strict mode.", _c_change_management),
    Control("CC7.4", "Dependency vulnerability management", "security",
            "Production requirements scanned by pip-audit.", _c_dependency_vuln_mgmt),
    Control("CC7.1", "Hard-coded secret detection", "security",
            "Non-silent tracked-file secret scanner.", _c_secret_detection),
    Control("CC6.6", "Abuse prevention / rate limiting", "security",
            "Rate limiter applied to sensitive routes.", _c_abuse_prevention),
    Control("CC8.1", "Backup & recovery", "availability",
            "Backup/restore ops + documented runbook.", _c_backup_recovery),
    Control("A1.2", "Availability monitoring", "availability",
            "Liveness/health endpoint exposed.", _c_availability),
    Control("PI1.1", "Processing integrity — audit trail", "processing_integrity",
            "HMAC-signed audit log router.", _c_audit_integrity),
    Control("P1.1", "Data-subject privacy rights", "privacy",
            "Self-service export + anonymisation router.", _c_privacy_rights),
]


def evaluate() -> dict:
    results = [c.evaluate() for c in CONTROLS]
    passed = sum(1 for r in results if r["status"] == "pass")
    total = len(results)
    by_tsc: dict[str, dict[str, int]] = {}
    for r in results:
        bucket = by_tsc.setdefault(r["tsc"], {"pass": 0, "not_implemented": 0})
        bucket[r["status"]] += 1
    return {
        "framework": "SOC 2 (AICPA Trust Services Criteria)",
        "note": "Engineering-control evidence only; not a certification or audit opinion.",
        "ok": passed == total,
        "passed": passed,
        "total": total,
        "by_tsc": by_tsc,
        "results": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="OrQuanta SOC 2 control evidence")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    report = evaluate()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for r in report["results"]:
            mark = "PASS" if r["status"] == "pass" else "GAP "
            print(f"[{mark}] {r['id']:<6} {r['title']}  ({r['tsc']})")
            print(f"          evidence: {r['evidence']}")
        print(f"RESULT: {report['passed']}/{report['total']} controls evidenced"
              f" — {'COMPLETE' if report['ok'] else 'GAPS REMAIN'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())