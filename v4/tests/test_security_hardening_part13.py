"""Security hardening regression tests for agent sandboxes and UIX patch authorization."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from v4.agents.ergo_agent_runtime import ExecutionContext
from v4.agents.ergo_agents import _safe_workspace_path, _tool_run_scoped_tests
from v4.agents.uix_agent import UIXAgent, UXPatch


def test_ergo_workspace_path_blocks_sensitive_env_git_and_db_files(tmp_path):
    ctx = ExecutionContext(
        execution_id="ex-1",
        trace_id="tr-1",
        agent_id="ag-1",
        user_id="u1",
        organization_id="org-1",
        user_role="member",
        workspace_root=str(tmp_path),
    )
    for bad in (".env.staging", ".env.test", ".git/HEAD", "orquanta_launch.db", "state.sqlite3", "api.secret", "../outside.py"):
        with pytest.raises(ValueError):
            _safe_workspace_path(bad, ctx)

    ok = _safe_workspace_path("v4/api/main.py", ctx)
    assert ok == (tmp_path / "v4" / "api" / "main.py").resolve()


@pytest.mark.asyncio
async def test_ergo_run_scoped_tests_blocked_in_production(monkeypatch, tmp_path):
    monkeypatch.setenv("ENV", "production")
    ctx = ExecutionContext(
        execution_id="ex-2",
        trace_id="tr-2",
        agent_id="ag-2",
        user_id="u1",
        organization_id="org-1",
        user_role="member",
        workspace_root=str(tmp_path),
    )
    with pytest.raises(ValueError, match="disabled in production"):
        await _tool_run_scoped_tests({"test_path": "v4/tests"}, ctx)


@pytest.mark.asyncio
async def test_uix_agent_apply_patch_enforces_frontend_src_jail_and_env(monkeypatch, tmp_path):
    outside = tmp_path / "secret.py"
    outside.write_text("SECRET='x'\n", encoding="utf-8")

    agent = UIXAgent()
    agent._patches["p-escape"] = UXPatch(
        patch_id="p-escape",
        issue_id="i1",
        file_path=str(outside),
        page="Outside",
        patch_type="aria_label",
        find="SECRET",
        replace="PUBLIC",
        description="escape attempt",
        auto_approved=True,
    )

    monkeypatch.setenv("ENV", "development")
    res = await agent.apply_patch("p-escape")
    assert res["success"] is False
    assert "escapes" in res["error"].lower()
    assert outside.read_text(encoding="utf-8") == "SECRET='x'\n"

    monkeypatch.setenv("ENV", "production")
    res_prod = await agent.apply_patch("p-escape")
    assert res_prod["success"] is False
    assert "disabled" in res_prod["error"].lower()


def test_uix_apply_patch_endpoint_requires_admin(monkeypatch):
    import uuid
    from v4.api.main import app
    from v4.api.middleware.auth import create_access_token, register_user

    monkeypatch.setenv("ENV", "development")
    member_email = f"uix-member-{uuid.uuid4().hex[:8]}@example.com"
    member_user = register_user(email=member_email, name="UIX Member", password="TestPassword123!")
    member_tok = create_access_token(
        user_id=member_user["id"],
        email=member_email,
        role="owner",
        org_id=member_user["organization_id"],
    )

    admin_email = f"uix-admin-{uuid.uuid4().hex[:8]}@example.com"
    admin_user = register_user(email=admin_email, name="UIX Admin", password="TestPassword123!")
    admin_tok = create_access_token(
        user_id=admin_user["id"],
        email=admin_email,
        role="admin",
        org_id=admin_user["organization_id"],
    )

    with TestClient(app) as client:
        r_member = client.post(
            "/api/v1/uix/patches/nonexistent/apply",
            headers={"Authorization": f"Bearer {member_tok}"},
        )
        assert r_member.status_code == 403

        r_admin_dev = client.post(
            "/api/v1/uix/patches/nonexistent/apply",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_admin_dev.status_code == 400

        monkeypatch.setenv("ENV", "production")
        r_admin_prod = client.post(
            "/api/v1/uix/patches/nonexistent/apply",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_admin_prod.status_code == 403
