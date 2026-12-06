"""Tests for SOC 2 control scaffolding (evidence-based, fail-closed)."""
from __future__ import annotations

import json

from v4.compliance import soc2


def test_report_shape_and_framework():
    report = soc2.evaluate()
    assert report["framework"].startswith("SOC 2")
    assert report["total"] == len(soc2.CONTROLS)
    assert report["passed"] + sum(
        v for b in report["by_tsc"].values() for k, v in b.items() if k == "not_implemented"
    ) >= report["total"]
    for r in report["results"]:
        assert set(r) >= {"id", "title", "tsc", "status", "evidence"}
        assert r["status"] in {"pass", "not_implemented"}
        assert r["evidence"], "every verdict must carry evidence"


def test_controls_have_unique_ids_and_known_tsc():
    ids = [c.id for c in soc2.CONTROLS]
    assert len(ids) == len(set(ids)), "control ids must be unique"
    known = {"security", "availability", "processing_integrity", "confidentiality", "privacy"}
    for c in soc2.CONTROLS:
        assert c.tsc in known, f"{c.id} has unknown TSC {c.tsc}"


def test_encryption_control_fails_closed_without_key(monkeypatch):
    monkeypatch.delenv("ORQUANTA_ENCRYPTION_KEY", raising=False)
    ok, evidence = soc2._c_encryption_at_rest()
    assert ok is False
    assert "present=False" in evidence


def test_encryption_control_passes_with_key(monkeypatch):
    monkeypatch.setenv("ORQUANTA_ENCRYPTION_KEY", "x")
    ok, evidence = soc2._c_encryption_at_rest()
    assert ok is True
    assert "present=True" in evidence


def test_access_control_requires_jwt(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    ok, _ = soc2._c_access_control()
    assert ok is False
    monkeypatch.setenv("JWT_SECRET_KEY", "x")
    ok, _ = soc2._c_access_control()
    assert ok is True


def test_check_exception_fails_closed():
    def boom():
        raise RuntimeError("kaboom")
    c = soc2.Control("TST", "t", "security", "d", boom)
    result = c.evaluate()
    assert result["status"] == "not_implemented"
    assert "check error" in result["evidence"]


def test_json_cli_emits_valid_json(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["soc2", "--json"])
    rc = soc2.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == payload["passed"] + sum(
        b.get("not_implemented", 0) for b in payload["by_tsc"].values()
    )
    assert rc in (0, 1)