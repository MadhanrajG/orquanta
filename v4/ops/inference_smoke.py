"""OrQuanta — Gated real-inference smoke (Phase 3 readiness).

Safe by default: this tool NEVER makes an external call unless BOTH
``GROQ_API_KEY`` is present AND ``--execute`` is passed. Without those it only
reports readiness and exits 0 (so it is safe to run in CI / on a workstation).

It performs a single, minimal chat completion through the real Groq adapter and
validates a non-empty answer — it does not allocate GPUs, spend money, or touch
billing. Secrets are never printed.

Usage:
    python -m v4.ops.inference_smoke                 # readiness only (no network)
    python -m v4.ops.inference_smoke --execute       # one real call (needs key)
    python -m v4.ops.inference_smoke --execute --model llama-3.1-8b-instant
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

DEFAULT_MODEL = "llama-3.1-8b-instant"


def run(execute: bool = False, model: str = DEFAULT_MODEL) -> tuple[int, list[str]]:
    """Return (exit_code, report_lines). Pure w.r.t. side effects except the
    single real call when execute=True and a key is present."""
    lines: list[str] = []
    key_present = bool(os.getenv("GROQ_API_KEY", "").strip())

    if not key_present:
        lines.append("SKIP: GROQ_API_KEY not set — real-inference smoke not run.")
        lines.append("Readiness: adapter available; set GROQ_API_KEY and pass --execute to run.")
        return 0, lines

    if not execute:
        lines.append("READY: GROQ_API_KEY present. (readiness only — pass --execute to make one real call)")
        return 0, lines

    # ── Real call path (explicitly opted in) ──────────────────────────────────
    from v4.inference.adapters import ChatCompletionRequest
    from v4.inference.groq_adapter import GroqAdapter

    request = ChatCompletionRequest(
        model=model,
        messages=[{"role": "user", "content": "Reply with exactly: ORQUANTA_OK"}],
        temperature=0.0,
        max_tokens=16,
    )

    async def _go():
        adapter = GroqAdapter()
        return await adapter.chat_completion(request, credentials=None)

    try:
        result = asyncio.run(_go())
    except Exception as exc:  # fail closed with a clear, secret-free message
        lines.append(f"FAIL: inference error: {type(exc).__name__}: {exc}")
        return 1, lines

    content = (result.content or "").strip()
    if not content:
        lines.append("FAIL: empty completion content.")
        return 1, lines

    usage = result.usage
    lines.append("PASS: real inference succeeded.")
    lines.append(f"  model={result.model} latency_ms={result.latency_ms} finish={result.finish_reason}")
    if usage is not None:
        lines.append(f"  tokens: prompt={getattr(usage, 'prompt_tokens', '?')} "
                     f"completion={getattr(usage, 'completion_tokens', '?')}")
    lines.append(f"  content_len={len(content)} (preview: {content[:24]!r})")
    return 0, lines


def main() -> int:
    ap = argparse.ArgumentParser(description="OrQuanta gated real-inference smoke")
    ap.add_argument("--execute", action="store_true", help="Make one real API call (requires GROQ_API_KEY).")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    code, lines = run(execute=args.execute, model=args.model)
    for ln in lines:
        print(ln)
    return code


if __name__ == "__main__":
    sys.exit(main())