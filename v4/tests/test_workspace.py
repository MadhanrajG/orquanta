"""
OrQuanta Phase 1 — AI Studio Workspace Tests

Tests the projects, conversations, messages, usage, and inference endpoints.
Uses the existing test database fixture (SQLite, in-memory via conftest).
"""

import pytest
import sys, os, uuid
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")


@pytest.fixture(scope="module")
def client():
    from v4.api.main import app
    with TestClient(app) as c:
        yield c


# ── Helpers ──────────────────────────────────────────────────────────────────

def register_user(client, email=None, password="TestPass123!", name="Test User"):
    """Register a user and return (email, token, org_id)."""
    if email is None:
        email = f"test-{uuid.uuid4().hex[:8]}@example.com"
    from v4.api.middleware.auth import register_user as _db_register_user, create_access_token
    user = _db_register_user(email=email, password=password, name=name)
    token = create_access_token(user["id"], user["email"], user.get("role", "user"), user.get("organization_id"))
    return email, token, user.get("organization_id"), user["id"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


# ── Authentication ──────────────────────────────────────────────────────────

def test_register_new_user(client):
    email = f"reg-{uuid.uuid4().hex[:8]}@example.com"
    res = client.post("/auth/register", json={
        "email": email, "password": "TestPass123!", "name": "Reg User",
    })
    assert res.status_code == 201
    assert "access_token" in res.json()


def test_register_duplicate_email(client):
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
    client.post("/auth/register", json={"email": email, "password": "TestPass123!", "name": "Dup"})
    res = client.post("/auth/register", json={"email": email, "password": "TestPass123!", "name": "Dup2"})
    assert res.status_code == 400


def test_login_success(client):
    email = f"login-{uuid.uuid4().hex[:8]}@example.com"
    client.post("/auth/register", json={"email": email, "password": "goodpass123!", "name": "Login"})
    res = client.post("/auth/login", json={"email": email, "password": "goodpass123!"})
    assert res.status_code == 200
    assert "access_token" in res.json()


def test_login_invalid_credentials(client):
    res = client.post("/auth/login", json={"email": "nonexistent@example.com", "password": "wrongpass"})
    assert res.status_code == 401


def test_jwt_wrong_algorithm_rejected(client):
    """JWT signed with a different secret must be rejected (wrong signature)."""
    import jwt
    wrong_secret_token = jwt.encode(
        {"sub": "user-1", "exp": 9999999999, "iat": 1},
        "wrong-secret-key",
        algorithm="HS256",
    )
    res = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {wrong_secret_token}"})
    assert res.status_code == 401


def test_jwt_malformed_rejected(client):
    """Malformed JWT must be rejected."""
    res = client.get("/api/v1/projects", headers={"Authorization": "Bearer not-a-jwt"})
    assert res.status_code == 401


def test_jwt_missing_sub_rejected(client):
    """JWT without sub claim must be rejected."""
    import jwt
    no_sub_token = jwt.encode(
        {"email": "test@example.com", "exp": 9999999999, "iat": 1},
        "test-secret-key-for-pytest-only-32bytes!!",
        algorithm="HS256",
    )
    res = client.get("/api/v1/projects", headers={"Authorization": f"Bearer {no_sub_token}"})
    assert res.status_code == 401


def test_unauthorized_access_denied(client):
    res = client.get("/api/v1/projects")
    assert res.status_code == 401


# ── Projects ────────────────────────────────────────────────────────────────

def test_create_project(client):
    _, token, org_id, user_id = register_user(client)
    res = client.post("/api/v1/projects", json={
        "name": "My First Project",
        "description": "A test project",
    }, headers=auth_headers(token))
    assert res.status_code == 201, f"Create project failed: {res.text}"
    data = res.json()
    assert data["name"] == "My First Project"
    assert data["user_id"] == user_id
    assert data["organization_id"] == org_id
    assert data["is_active"] is True


def test_list_projects(client):
    _, token, org_id, user_id = register_user(client)
    # Create two projects
    client.post("/api/v1/projects", json={"name": "Project A"}, headers=auth_headers(token))
    client.post("/api/v1/projects", json={"name": "Project B"}, headers=auth_headers(token))
    res = client.get("/api/v1/projects", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 2


def test_get_project(client):
    _, token, org_id, user_id = register_user(client)
    create_res = client.post("/api/v1/projects", json={"name": "Get Test"}, headers=auth_headers(token))
    project_id = create_res.json()["id"]
    res = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers(token))
    assert res.status_code == 200
    assert res.json()["id"] == project_id


def test_rename_project(client):
    _, token, _, user_id = register_user(client)
    create_res = client.post("/api/v1/projects", json={"name": "Original Name"}, headers=auth_headers(token))
    project_id = create_res.json()["id"]
    res = client.put(f"/api/v1/projects/{project_id}", json={"name": "Renamed Name"}, headers=auth_headers(token))
    assert res.status_code == 200
    assert res.json()["name"] == "Renamed Name"


def test_delete_project(client):
    _, token, _, _ = register_user(client)
    create_res = client.post("/api/v1/projects", json={"name": "To Delete"}, headers=auth_headers(token))
    project_id = create_res.json()["id"]
    res = client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers(token))
    assert res.status_code == 204
    # Verify it's gone
    get_res = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers(token))
    assert get_res.status_code == 404


def test_cross_tenant_project_access_denied(client):
    # User A creates a project
    _, token_a, _, user_id_a = register_user(client, email=f"usera-{uuid.uuid4().hex[:8]}@example.com")
    create_res = client.post("/api/v1/projects", json={"name": "User A Project"}, headers=auth_headers(token_a))
    project_id = create_res.json()["id"]

    # User B tries to access User A's project
    _, token_b, _, user_id_b = register_user(client, email=f"userb-{uuid.uuid4().hex[:8]}@example.com")
    assert user_id_a != user_id_b, "Users should have different IDs"

    res = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers(token_b))
    assert res.status_code == 404, f"Cross-tenant access should be denied, got {res.status_code}"


# ── Conversations ───────────────────────────────────────────────────────────

def test_create_conversation(client):
    _, token, org_id, user_id = register_user(client)
    # Create a project first
    proj_res = client.post("/api/v1/projects", json={"name": "Chat Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]

    res = client.post("/api/v1/conversations", json={
        "project_id": project_id,
        "title": "My Conversation",
    }, headers=auth_headers(token))
    assert res.status_code == 201, f"Create conversation failed: {res.text}"
    data = res.json()
    assert data["title"] == "My Conversation"
    assert data["project_id"] == project_id
    assert data["user_id"] == user_id


def test_list_conversations(client):
    _, token, _, _ = register_user(client)
    proj_res = client.post("/api/v1/projects", json={"name": "Conv Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]

    client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Conv 1"}, headers=auth_headers(token))
    client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Conv 2"}, headers=auth_headers(token))

    res = client.get(f"/api/v1/conversations?project_id={project_id}", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 2


def test_get_conversation(client):
    _, token, _, user_id = register_user(client)
    proj_res = client.post("/api/v1/projects", json={"name": "Get Conv Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]
    create_res = client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Get Conv"}, headers=auth_headers(token))
    conversation_id = create_res.json()["id"]

    res = client.get(f"/api/v1/conversations/{conversation_id}", headers=auth_headers(token))
    assert res.status_code == 200
    assert res.json()["id"] == conversation_id


def test_update_conversation_title(client):
    _, token, _, _ = register_user(client)
    proj_res = client.post("/api/v1/projects", json={"name": "Rename Conv Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]
    create_res = client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Old Title"}, headers=auth_headers(token))
    conversation_id = create_res.json()["id"]

    res = client.put(f"/api/v1/conversations/{conversation_id}", json={"title": "New Title"}, headers=auth_headers(token))
    assert res.status_code == 200
    assert res.json()["title"] == "New Title"


def test_delete_conversation(client):
    _, token, _, _ = register_user(client)
    proj_res = client.post("/api/v1/projects", json={"name": "Delete Conv Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]
    create_res = client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Delete Me"}, headers=auth_headers(token))
    conversation_id = create_res.json()["id"]

    res = client.delete(f"/api/v1/conversations/{conversation_id}", headers=auth_headers(token))
    assert res.status_code == 204

    get_res = client.get(f"/api/v1/conversations/{conversation_id}", headers=auth_headers(token))
    assert get_res.status_code == 404


def test_cross_tenant_conversation_access_denied(client):
    # User A creates a project and conversation
    _, token_a, _, user_id_a = register_user(client, email=f"convusera-{uuid.uuid4().hex[:8]}@example.com")
    proj_res = client.post("/api/v1/projects", json={"name": "Cross Tenant Project"}, headers=auth_headers(token_a))
    project_id = proj_res.json()["id"]
    conv_res = client.post("/api/v1/conversations", json={"project_id": project_id, "title": "User A Conv"}, headers=auth_headers(token_a))
    conversation_id = conv_res.json()["id"]

    # User B tries to access
    _, token_b, _, user_id_b = register_user(client, email=f"convuserb-{uuid.uuid4().hex[:8]}@example.com")
    assert user_id_a != user_id_b

    res = client.get(f"/api/v1/conversations/{conversation_id}", headers=auth_headers(token_b))
    assert res.status_code == 404


# ── Messages ────────────────────────────────────────────────────────────────

def test_create_and_list_messages(client):
    _, token, _, _ = register_user(client)
    proj_res = client.post("/api/v1/projects", json={"name": "Msg Project"}, headers=auth_headers(token))
    project_id = proj_res.json()["id"]
    conv_res = client.post("/api/v1/conversations", json={"project_id": project_id, "title": "Msg Conv"}, headers=auth_headers(token))
    conversation_id = conv_res.json()["id"]

    # Create a user message
    res = client.post("/api/v1/messages", json={
        "conversation_id": conversation_id,
        "role": "user",
        "content": "Hello, AI!",
        "model": "llama-3.1-8b-groq",
    }, headers=auth_headers(token))
    assert res.status_code == 201
    assert res.json()["role"] == "user"
    assert res.json()["content"] == "Hello, AI!"

    # List messages
    res = client.get(f"/api/v1/messages?conversation_id={conversation_id}", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["content"] == "Hello, AI!"


def test_messages_require_conversation_access(client):
    _, token, _, _ = register_user(client)
    # Try to create a message in a non-existent conversation
    res = client.post("/api/v1/messages", json={
        "conversation_id": "nonexistent-conversation-id",
        "role": "user",
        "content": "Test",
    }, headers=auth_headers(token))
    assert res.status_code == 404


# ── Usage ───────────────────────────────────────────────────────────────────

def test_record_and_list_usage(client):
    _, token, org_id, user_id = register_user(client)
    res = client.post("/api/v1/usage", json={
        "organization_id": org_id,
        "provider": "groq",
        "model": "llama-3.1-8b-groq",
        "input_tokens": 100,
        "output_tokens": 50,
        "total_tokens": 150,
        "cost_usd": 0.0075,
        "duration_ms": 500,
        "status": "success",
    }, headers=auth_headers(token))
    assert res.status_code == 201
    assert res.json()["provider"] == "groq"
    assert res.json()["total_tokens"] == 150

    # List usage
    res = client.get("/api/v1/usage", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1

    # Summary
    res = client.get("/api/v1/usage/summary", headers=auth_headers(token))
    assert res.status_code == 200
    summary = res.json()
    assert summary["record_count"] == 1
    assert summary["total_tokens"] == 150
    assert summary["total_cost_usd"] == 0.0075


def test_usage_cannot_fabricate_organization_id(client):
    """Client-submitted organization_id must be ignored; server uses JWT org_id."""
    _, token, org_id, user_id = register_user(client)
    # Register a second user to get a different org_id
    _, token_b, org_id_b, _ = register_user(client, email=f"other-{uuid.uuid4().hex[:8]}@example.com")
    assert org_id != org_id_b, "Users should have different organizations"

    # User A tries to record usage claiming User B's organization
    res = client.post("/api/v1/usage", json={
        "organization_id": org_id_b,  # Fabricated org_id
        "provider": "groq",
        "model": "llama-3.1-8b-groq",
        "input_tokens": 100,
        "output_tokens": 50,
        "total_tokens": 150,
        "cost_usd": 0.0075,
        "status": "success",
    }, headers=auth_headers(token))
    assert res.status_code == 201
    # The record should be under User A's org, not the fabricated one
    assert res.json()["organization_id"] == org_id
    assert res.json()["organization_id"] != org_id_b

    # User A's usage list should show their own org's record
    res = client.get("/api/v1/usage", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["organization_id"] == org_id


def test_usage_failed_status_recorded(client):
    """Failed (non-success) usage records are created but flagged."""
    _, token, org_id, user_id = register_user(client)
    res = client.post("/api/v1/usage", json={
        "organization_id": org_id,
        "provider": "groq",
        "model": "llama-3.1-8b-groq",
        "input_tokens": 100,
        "output_tokens": 0,
        "total_tokens": 100,
        "cost_usd": 0.0,
        "status": "error",
    }, headers=auth_headers(token))
    assert res.status_code == 201
    assert res.json()["status"] == "error"


def test_usage_requires_auth(client):
    """Usage endpoint requires authentication."""
    res = client.post("/api/v1/usage", json={
        "organization_id": "some-org",
        "provider": "groq",
        "model": "test-model",
        "input_tokens": 10,
        "output_tokens": 10,
        "total_tokens": 20,
        "cost_usd": 0.001,
    })
    assert res.status_code == 401


def test_usage_list_requires_auth(client):
    """Usage list endpoint requires authentication."""
    res = client.get("/api/v1/usage")
    assert res.status_code == 401


def test_usage_summary_requires_auth(client):
    """Usage summary endpoint requires authentication."""
    res = client.get("/api/v1/usage/summary")
    assert res.status_code == 401


def test_cross_tenant_usage_access_denied(client):
    # User A records usage
    _, token_a, org_id_a, user_id_a = register_user(client, email=f"usageusera-{uuid.uuid4().hex[:8]}@example.com")
    client.post("/api/v1/usage", json={
        "organization_id": org_id_a,
        "provider": "groq",
        "model": "test-model",
        "input_tokens": 10,
        "output_tokens": 10,
        "total_tokens": 20,
        "cost_usd": 0.001,
    }, headers=auth_headers(token_a))

    # User B lists usage — should only see their own
    _, token_b, _, user_id_b = register_user(client, email=f"usageuserb-{uuid.uuid4().hex[:8]}@example.com")
    assert user_id_a != user_id_b

    res = client.get("/api/v1/usage", headers=auth_headers(token_b))
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 0, f"User B should not see User A's usage, got {len(data)} records"


# ── Inference (Mock Mode) ──────────────────────────────────────────────────

def test_inference_mock_mode(client):
    _, token, _, _ = register_user(client)
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
        "max_tokens": 100,
    }, headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert "choices" in data
    assert data["choices"][0]["message"]["content"].startswith("[MOCK")
    assert data.get("x_orquanta", {}).get("provider") == "mock"


def test_inference_unsupported_model(client):
    _, token, _, _ = register_user(client)
    res = client.post("/v1/chat/completions", json={
        "model": "nonexistent-model-xyz",
        "messages": [{"role": "user", "content": "Hello"}],
    }, headers=auth_headers(token))
    assert res.status_code == 503


def test_list_models(client):
    _, token, _, _ = register_user(client)
    res = client.get("/v1/models", headers=auth_headers(token))
    assert res.status_code == 200
    data = res.json()
    assert "data" in data
    assert len(data["data"]) > 0


def test_inference_without_auth(client):
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
    })
    assert res.status_code == 401  # Authentication required for inference


def test_inference_with_invalid_token(client):
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
    }, headers={"Authorization": "Bearer invalid-token-xyz"})
    assert res.status_code == 401


def test_inference_with_expired_token(client):
    import jwt
    # Create an expired JWT
    expired_payload = {
        "sub": "test-user",
        "email": "expired@example.com",
        "role": "user",
        "exp": 1,  # Long expired
        "iat": 1,
        "type": "access",
    }
    expired_token = jwt.encode(expired_payload, "test-secret-key-for-pytest-only-32bytes!!", algorithm="HS256")
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
    }, headers={"Authorization": f"Bearer {expired_token}"})
    assert res.status_code == 401


def test_inference_with_sk_orq_key(client):
    # sk-orq- keys without a valid entry should be rejected
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
    }, headers={"Authorization": "Bearer sk-orq-invalid-key-12345"})
    assert res.status_code == 401


def test_inference_with_valid_jwt(client):
    _, token, _, _ = register_user(client)
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Hello"}],
    }, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert "choices" in data


# ── End-to-End Workflow ─────────────────────────────────────────────────────

def test_full_workflow(client):
    """Complete customer journey: register -> project -> conversation -> message -> inference."""
    # 1. Register
    email = f"workflow-{uuid.uuid4().hex[:8]}@example.com"
    res = client.post("/auth/register", json={"email": email, "password": "WorkflowPass123!", "name": "Workflow User"})
    assert res.status_code == 201
    token = res.json()["access_token"]

    # 2. Login
    res = client.post("/auth/login", json={"email": email, "password": "WorkflowPass123!"})
    assert res.status_code == 200

    # 3. Create project
    res = client.post("/api/v1/projects", json={"name": "Workflow Project"}, headers=auth_headers(token))
    assert res.status_code == 201
    project_id = res.json()["id"]

    # 4. Create conversation
    res = client.post("/api/v1/conversations", json={
        "project_id": project_id, "title": "Workflow Conversation",
    }, headers=auth_headers(token))
    assert res.status_code == 201
    conversation_id = res.json()["id"]

    # 5. Send message
    res = client.post("/api/v1/messages", json={
        "conversation_id": conversation_id,
        "role": "user",
        "content": "Explain how an AI application works.",
        "model": "llama-3.1-8b-groq",
    }, headers=auth_headers(token))
    assert res.status_code == 201

    # 6. Get inference
    res = client.post("/v1/chat/completions", json={
        "model": "llama-3.1-8b-groq",
        "messages": [{"role": "user", "content": "Explain how an AI application works."}],
    }, headers=auth_headers(token))
    assert res.status_code == 200

    # 7. List messages
    res = client.get(f"/api/v1/messages?conversation_id={conversation_id}", headers=auth_headers(token))
    assert res.status_code == 200
    messages = res.json()
    assert len(messages) >= 1

    # 8. Usage summary
    res = client.get("/api/v1/usage/summary", headers=auth_headers(token))
    assert res.status_code == 200
