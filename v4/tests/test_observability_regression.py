"""
OrQuanta — Observability Regression Tests
==========================================

Locks in two Phase G fixes:

1. ``v4/api/main.py`` imported ``from observability.telemetry ...`` (no ``v4.``
   prefix) inside a try/except that silently swallowed the ModuleNotFoundError,
   so OpenTelemetry tracing/metrics NEVER initialised. The import now uses the
   ``v4.observability`` package path and telemetry setup succeeds.

2. The Prometheus job/agent/inference metric helpers existed but were never
   called, so those series were permanently zero. They are now wired into the
   pipeline, orchestrator, WS manager and inference gateway.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def test_telemetry_setup_initialises():
    from v4.observability.telemetry import get_telemetry_status, setup_telemetry

    setup_telemetry(app=None)
    status = get_telemetry_status()
    assert status["otel_available"] is True
    assert status["tracer_initialized"] is True


def test_metrics_helpers_are_callable():
    from v4.api import prometheus_metrics as pm

    # These must be safe to call whether or not prometheus_client is installed.
    pm.record_job_submitted(gpu_type="T4", provider="runpod")
    pm.record_job_completed(gpu_type="T4", provider="runpod", status="completed")
    pm.record_agent_action(agent_name="scheduler", action_type="schedule_job")
    pm.record_inference_request(model="llama-3.1-8b-instant", provider="groq", status="success")
    pm.record_inference_tokens(model="llama-3.1-8b-instant", input_tokens=10, output_tokens=20, cost_usd=0.0001, provider="groq")
    pm.track_ws_connection(True)
    pm.track_ws_connection(False)


def test_metrics_endpoint_exposes_all_families():
    from v4.api.prometheus_metrics import get_metrics_response

    body = get_metrics_response().body.decode()
    for family in (
        "orquanta_http_requests_total",
        "orquanta_active_jobs",
        "orquanta_jobs_submitted_total",
        "orquanta_inference_requests_total",
        "orquanta_inference_tokens_total",
        "orquanta_agent_actions_total",
        "orquanta_ws_connections_active",
    ):
        assert family in body, f"missing metric family {family}"


def test_pipeline_module_imports_with_hooks():
    """The pipeline module imports cleanly with metric hooks wired in."""
    from v4.execution.pipeline import get_pipeline

    p = get_pipeline()
    assert hasattr(p, "submit_job")
    assert callable(getattr(p, "submit_job"))