"""Deployment readiness orchestration (injected I/O; no network/provider)."""
from __future__ import annotations

import asyncio

import pytest

from v4.inference.deployment_provisioner import (
    advance_deployment,
    poll_health,
    run_provisioning_pass,
)
from v4.inference.vllm_adapter import DeploymentRecord


class _Resp:
    def __init__(self, status: int):
        self.status = status


def _record(*, is_real=True, status="provisioning", endpoint="http://x/v1", instance_id=None):
    return DeploymentRecord(
        deployment_id="dep-1", model_id="m", hf_id="h", engine="vllm", quantisation="",
        gpu_model="H100", gpu_count=1, provider="runpod", region="us",
        status=status, organization_id="org-1", is_real=is_real,
        inference_endpoint=endpoint, instance_id=instance_id,
    )


async def _no_sleep(_):
    return None


def test_poll_health_success():
    calls = {"n": 0}

    async def get(url):
        calls["n"] += 1
        return _Resp(200 if calls["n"] >= 2 else 503)

    ok = asyncio.run(poll_health("http://x/health", timeout_s=100, interval_s=0, sleep=_no_sleep, get=get))
    assert ok is True
    assert calls["n"] == 2


def test_poll_health_timeout():
    async def get(url):
        return _Resp(500)

    ok = asyncio.run(poll_health("http://x/health", timeout_s=0.05, interval_s=0.01, sleep=_no_sleep, get=get))
    assert ok is False


def test_poll_health_no_probe_is_false():
    assert asyncio.run(poll_health("http://x", get=None)) is False
    assert asyncio.run(poll_health("", get=None)) is False


def test_advance_mock_is_skipped():
    rec = _record(is_real=False)
    out = asyncio.run(advance_deployment(rec, get=None))
    assert out["skipped"] == "mock"
    assert rec.status == "provisioning"


def test_advance_terminal_is_skipped():
    rec = _record(status="ready")
    out = asyncio.run(advance_deployment(rec, get=None))
    assert out["skipped"] == "terminal"


def test_advance_no_probe_does_not_fail():
    rec = _record(endpoint=None)
    out = asyncio.run(advance_deployment(rec, get=None))
    assert out["skipped"] == "no_endpoint"
    assert rec.status == "provisioning"  # not falsely failed

    rec2 = _record(endpoint="http://x/v1")
    out2 = asyncio.run(advance_deployment(rec2, get=None))
    assert out2["skipped"] == "no_probe"
    assert rec2.status == "provisioning"


def test_advance_becomes_ready_and_persists_instance():
    rec = _record(instance_id=None)

    async def get(url):
        return _Resp(200)

    out = asyncio.run(advance_deployment(rec, instance_id="i-123", get=get, timeout_s=10, interval_s=0, sleep=_no_sleep))
    assert out["status"] == "ready"
    assert rec.status == "ready"
    assert rec.instance_id == "i-123"
    assert rec.ready_at is not None


def test_advance_timeout_becomes_failed():
    rec = _record()

    async def get(url):
        return _Resp(503)

    out = asyncio.run(advance_deployment(rec, get=get, timeout_s=0.05, interval_s=0.01, sleep=_no_sleep))
    assert out["status"] == "failed"
    assert rec.status == "failed"
    assert "timed out" in (rec.failure_reason or "")


def test_provisioning_pass_disabled_by_default(monkeypatch):
    monkeypatch.setenv("DEPLOY_PROVISION_ENABLED", "false")
    import importlib
    import v4.inference.deployment_provisioner as dp
    importlib.reload(dp)
    out = asyncio.run(dp.run_provisioning_pass(get=None))
    assert out["skipped"] == "disabled"