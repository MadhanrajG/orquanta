"""Tests for the aggregated security scanner (A2) missing-tool handling.

Verifies the Phase-2 mandate: CI scanners must not silently pass when a scanner
is missing. `--strict` promotes SKIPPED to failure; `--require TOOL` fails when
a named tool did not pass.
"""
from __future__ import annotations

import json

from v4.ops import security_scan


def _patch(monkeypatch, results):
    """Force the three scanners to return the given result dicts."""
    seq = iter(results)
    monkeypatch.setattr(security_scan, "scan_bandit", lambda: next(seq))
    monkeypatch.setattr(security_scan, "scan_pip_audit", lambda: next(seq))
    monkeypatch.setattr(security_scan, "scan_npm", lambda: next(seq))


_PASS = {"tool": "x", "status": "pass", "exit": 0}


def test_all_pass_returns_zero(monkeypatch):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "pass", "exit": 0},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan"])
    assert security_scan.main() == 0


def test_fail_tool_returns_nonzero(monkeypatch):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "fail", "exit": 1},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan"])
    assert security_scan.main() == 1


def test_skip_is_silent_pass_by_default(monkeypatch):
    # Default (portable) mode: a missing tool is SKIPPED and does NOT fail.
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "skipped", "reason": "not installed"},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan"])
    assert security_scan.main() == 0


def test_strict_promotes_skip_to_failure(monkeypatch):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "skipped", "reason": "not installed"},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan", "--strict"])
    assert security_scan.main() == 1


def test_require_missing_tool_fails(monkeypatch):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "skipped", "reason": "not installed"},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan", "--require", "bandit"])
    assert security_scan.main() == 1


def test_require_present_tool_passes(monkeypatch):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "pass", "exit": 0},
        {"tool": "pip-audit", "status": "skipped", "reason": "not installed"},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan", "--require", "bandit"])
    assert security_scan.main() == 0


def test_json_reports_strict_and_missing(monkeypatch, capsys):
    _patch(monkeypatch, [
        {"tool": "bandit", "status": "skipped", "reason": "not installed"},
        {"tool": "pip-audit", "status": "pass", "exit": 0},
        {"tool": "npm audit", "status": "pass", "exit": 0},
    ])
    monkeypatch.setattr("sys.argv", ["security_scan", "--json", "--require", "bandit"])
    rc = security_scan.main()
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["ok"] is False
    assert payload["missing_required"] == ["bandit"]