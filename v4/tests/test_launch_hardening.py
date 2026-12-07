"""OrQuanta 2.0 — Global Launch Hardening Verification Tests (DLQ, CI/CD, & Production Manifests)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]


def test_job_task_on_failure_records_dead_letter_event():
    from v4.execution import job_db
    from v4.execution.tasks import JobTask

    job = job_db.create_job(
        intent="DLQ verification test job",
        gpu_type="CPU",
        gpu_count=1,
        user_id="dlq-user",
        organization_id="dlq-org",
        provider="local",
        max_cost_usd=0.0,
    )
    task_obj = JobTask()
    with patch("v4.execution.tasks._push_dlq_record") as mock_dlq:
        task_obj.on_failure(
            RuntimeError("simulated terminal worker error"),
            "celery-task-dlq-1",
            (),
            {"job_id": job["id"]},
            None,
        )
        mock_dlq.assert_called_once()

    after = job_db.get_job(job["id"], organization_id="dlq-org")
    assert after is not None
    assert after["status"] == "failed"
    events = job_db.get_job_events(job["id"], organization_id="dlq-org")
    assert any(ev.get("event_type") == "dead_letter" for ev in events)


def test_production_deployment_manifests_enforce_fail_closed_flags():
    render_yml = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert render_yml.count("REQUIRE_DURABLE_QUEUE") >= 3
    assert render_yml.count("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK") >= 3
    assert render_yml.count("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION") >= 3
    assert "orquanta-worker" in render_yml
    assert "orquanta-beat" in render_yml

    compose_prod = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "REQUIRE_DURABLE_QUEUE=true" in compose_prod
    assert "ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK=false" in compose_prod
    assert "ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=false" in compose_prod
    assert "celery_worker:" in compose_prod
    assert "celery_beat:" in compose_prod


def test_deploy_workflow_enforces_full_frontend_cve_audit_and_browser_e2e():
    wf = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
    assert "npm test" in wf
    assert "--require pip-audit" in wf
    assert "npm audit --omit=dev --audit-level=high" in wf
    assert "safety check -r requirements_deploy.txt --full-report || true" not in wf
    assert "browser-e2e:" in wf
    assert "test_phase3_browser_customer_journeys.py" in wf
    assert "test_migration_roundtrip.py" in wf
    assert "deploy-render:" in wf


def test_email_verification_register_verify_and_login_gate(monkeypatch):
    import uuid
    from fastapi.testclient import TestClient
    from v4.api.main import app, _issue_verification_token

    tc = TestClient(app)
    uid = uuid.uuid4().hex[:8]
    email = f"verify_{uid}@orquanta.test"

    reg = tc.post(
        "/auth/register",
        json={"email": email, "password": "StrongPass#123", "name": "Verify User"},
    )
    assert reg.status_code == 201
    reg_body = reg.json()
    assert reg_body["email_verified"] is False
    token = reg_body["access_token"]
    user_id = reg_body["user_id"]

    # Optional strict gate blocks unverified login when REQUIRE_EMAIL_VERIFICATION=true
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "true")
    blocked = tc.post("/auth/login", json={"email": email, "password": "StrongPass#123"})
    assert blocked.status_code == 403

    # Request & verify with signed token
    req_v = tc.post("/auth/request-verification", json={"email": email})
    assert req_v.status_code == 200
    verify_tok = _issue_verification_token(email, user_id)
    ver = tc.post("/auth/verify-email", json={"token": verify_tok})
    assert ver.status_code == 200
    assert ver.json()["verified"] is True

    # /auth/me reflects verified status and login succeeds even under strict flag
    me = tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email_verified"] is True

    allowed = tc.post("/auth/login", json={"email": email, "password": "StrongPass#123"})
    assert allowed.status_code == 200
    monkeypatch.delenv("REQUIRE_EMAIL_VERIFICATION", raising=False)
