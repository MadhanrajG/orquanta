"""Tests for the gated real-inference smoke (safe-by-default, no network)."""
from __future__ import annotations

from v4.ops import inference_smoke


def test_skips_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    code, lines = inference_smoke.run(execute=True)  # even with --execute, no key => skip
    assert code == 0
    assert any("SKIP" in l for l in lines)


def test_readiness_only_does_not_call_network(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    # If a real call were attempted it would import the adapter; guard by making
    # asyncio.run explode to prove execute=False never reaches the network path.
    def _boom(*a, **k):
        raise AssertionError("network path must not run in readiness mode")
    monkeypatch.setattr(inference_smoke.asyncio, "run", _boom)
    code, lines = inference_smoke.run(execute=False)
    assert code == 0
    assert any("READY" in l for l in lines)


def test_execute_success_with_fake_adapter(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")

    class _Usage:
        prompt_tokens = 7
        completion_tokens = 3

    class _Result:
        content = "ORQUANTA_OK"
        model = "llama-3.1-8b-instant"
        latency_ms = 42
        finish_reason = "stop"
        usage = _Usage()

    class _Adapter:
        def __init__(self, *a, **k):
            pass

        async def chat_completion(self, request, credentials):
            return _Result()

    import v4.inference.groq_adapter as groq
    monkeypatch.setattr(groq, "GroqAdapter", _Adapter)
    code, lines = inference_smoke.run(execute=True)
    assert code == 0
    assert any("PASS" in l for l in lines)


def test_execute_empty_content_fails(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")

    class _Result:
        content = "   "
        model = "m"
        latency_ms = 1
        finish_reason = None
        usage = None

    class _Adapter:
        def __init__(self, *a, **k):
            pass

        async def chat_completion(self, request, credentials):
            return _Result()

    import v4.inference.groq_adapter as groq
    monkeypatch.setattr(groq, "GroqAdapter", _Adapter)
    code, lines = inference_smoke.run(execute=True)
    assert code == 1
    assert any("FAIL" in l for l in lines)


def test_execute_error_fails_closed(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")

    class _Adapter:
        def __init__(self, *a, **k):
            pass

        async def chat_completion(self, request, credentials):
            raise RuntimeError("boom")

    import v4.inference.groq_adapter as groq
    monkeypatch.setattr(groq, "GroqAdapter", _Adapter)
    code, lines = inference_smoke.run(execute=True)
    assert code == 1
    assert any("FAIL" in l for l in lines)