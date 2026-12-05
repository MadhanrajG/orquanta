"""
Lightweight hard-coded secret scanner used by CI and by the regression tests.

Single source of truth: `.github/workflows/integration-tests.yml` runs
`python -m v4.security.secret_scan`, and tests import this module, so the
scanner CI executes is the scanner that is tested.

Scope: every git-tracked text file (fallback: v4/ when git is unavailable).
Output: FILE | CATEGORY | COUNT -- secret values are never printed.
This is a guard-rail, not a Gitleaks replacement: no entropy analysis and no
history scanning.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

CATEGORIES = (
    ("OPENAI_KEY", r"sk-[A-Za-z0-9]{48,}"),
    ("OPENAI_PROJECT_KEY", r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}"),
    ("ANTHROPIC_KEY", r"sk-ant-[A-Za-z0-9_\-]{40,}"),
    ("GROQ_KEY", r"gsk_[A-Za-z0-9]{40,}"),
    ("GOOGLE_API_KEY", r"AIza[0-9A-Za-z_\-]{35}"),
    ("AWS_KEY", r"AKIA[A-Z0-9]{16}"),
    ("GITHUB_TOKEN", r"ghp_[A-Za-z0-9]{36}"),
    ("GITHUB_SECRET", r"ghs_[A-Za-z0-9]{36}"),
    ("GITHUB_FINE_GRAINED_PAT", r"github_pat_[A-Za-z0-9_]{50,}"),
    ("STRIPE_LIVE_KEY", r"(?:sk|rk)_live_[A-Za-z0-9]{20,}"),
    ("SLACK_TOKEN", r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    ("PRIVATE_KEY", r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    ("PROD_POSTGRES_URL", r"postgres(?:ql)?(?:\+\w+)?://[^@\s:/]+:[^@\s]+@[^\s/?#'\"]+"),
    ("PROD_REDIS_URL", r"rediss?://[^@\s]*:[^@\s]+@[^\s/?#'\"]+"),
)
_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in CATEGORIES)

LOCALHOST_HOSTNAMES = {
    "localhost", "127.0.0.1", "::1", "0.0.0.0",
    # Documentation / test-only hostnames (RFC 2606, RFC 3849) and CI service names
    "db.example.com", "example.com", "2001:db8::1", "fe80::1", "fe80::1%25eth0",
    "postgres", "redis", "db", "host", "user",
}
_PLACEHOLDER_MARKERS = ("<", "${", "xxx", "your-", "placeholder")
URL_CATEGORIES = {"PROD_POSTGRES_URL", "PROD_REDIS_URL"}
SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".woff", ".woff2", ".ttf",
    ".db", ".sqlite", ".pyc", ".lock", ".map", ".pdf", ".zip",
}
SKIP_NAMES = {"package-lock.json"}
# Directories excluded from the filesystem scan. Test suites intentionally
# contain non-production fixture credentials (fake AWS keys, prod-looking
# Postgres URLs) used to exercise the scanner and URL normalisation; they are
# never deployed, so they are not real secret leaks. Production code is scanned
# in full. The scanner's own unit tests call scan_text() directly and are
# unaffected by this filesystem-level exclusion.
SKIP_DIRS = {"tests", "node_modules", "__pycache__", ".git"}


class ScannerError(Exception):
    pass


def _hostname_of(match_text: str):
    """Lower-cased hostname of a URL match (handles bracketed IPv6); None if malformed."""
    try:
        host = urlparse(match_text).hostname
        if host is not None:
            return host.lower()
    except Exception:
        pass
    m = re.search(r"@\[([^\]]+)\]", match_text)
    return m.group(1).lower() if m else None


def scan_text(text: str):
    findings = []
    for category, regex in _COMPILED:
        count = 0
        for match in regex.finditer(text):
            value = match.group(0)
            if category in URL_CATEGORIES:
                hostname = _hostname_of(value) or ""
                if hostname in LOCALHOST_HOSTNAMES:
                    continue
                if any(m in value.lower() for m in _PLACEHOLDER_MARKERS):
                    continue
            elif category == "AWS_KEY" and value.endswith("EXAMPLE"):
                continue
            count += 1
        if count:
            findings.append((category, count))
    return findings


def scan_file(path: Path):
    """Scan one file. Return [(category, count), ...]. Raise ScannerError on read errors."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ScannerError(f"failed to read {path}: {exc}") from exc
    return scan_text(text)


def _candidate_files(root: Path):
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
        ).stdout.decode("utf-8", "replace")
        files = [root / p for p in out.split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        files = [p for p in (root / "v4").rglob("*") if p.is_file()]
    return sorted(
        p for p in files
        if p.is_file() and p.suffix.lower() not in SKIP_SUFFIXES and p.name not in SKIP_NAMES
        and not (SKIP_DIRS & set(p.parts))
    )


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]) if argv else Path.cwd()
    if not root.is_dir():
        print(f"::error::scan root not found: {root}", file=sys.stderr)
        return 2
    total = 0
    for path in _candidate_files(root):
        try:
            found = scan_file(path)
        except ScannerError as exc:
            print(f"::error::{exc}", file=sys.stderr)
            return 2
        for category, count in found:
            print(f"{path.relative_to(root)} | {category} | {count}")
            total += count
    if total:
        print(f"::error::Hard-coded secrets detected ({total} findings)", file=sys.stderr)
        return 1
    print("No hard-coded secrets found in tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
