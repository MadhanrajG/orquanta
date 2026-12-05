"""
OrQuanta Batch 2B — Policy Enforcement at Execution Boundary Tests

Tests the central Policy Decision and Enforcement Engine (PDP/PEP):
- Policy evaluation (default deny, specific allow, cross-tenant deny, budget)
- Enforcer behavior (DENY → PolicyDeniedError, REQUIRE_APPROVAL → ApprovalRequiredError)
- Audit bus (append-only, query by tenant/actor/resource/decision)
- Policy store (default policies, add/get/list/disable)
- Cross-tenant isolation

NO real infrastructure required. Pure unit tests.
"""
from __future__ import annotations

import uuid
import pytest

from v4.security.policy_engine import (
    PolicyEngine,
    Enforcer,
    PolicyStore,
    AuditBus,
    Policy,
    Decision,
    RiskLevel,
    PolicyDeniedError,
    ApprovalRequiredError,
    get_policy_engine,
    get_enforcer,
    get_policy_store,
    get_audit_bus,
    _POLICY_STORE,
    _AUDIT_BUS,
)


# ---------------------------------------------------------------------------
# Fixtures: fresh engine + store per test to avoid cross-test contamination
# ---------------------------------------------------------------------------

@pytest.fixture
def store():
    """Fresh PolicyStore with default policies loaded."""
    return PolicyStore()


@pytest.fixture
def engine(store):
    """Fresh PolicyEngine with the given store."""
    return PolicyEngine(store=store)


@pytest.fixture
def enforcer(engine):
    """Fresh Enforcer with the given engine."""
    return Enforcer(engine=engine)


# ---------------------------------------------------------------------------
# Default policies loaded
# ---------------------------------------------------------------------------

def test_default_policies_loaded(store):
    """PolicyStore loads all 8 built-in baseline policies."""
    policies = store.list_all()
    ids = {p.policy_id for p in policies}
    expected = {
        "p-model-deploy-review",
        "p-agent-exec-restrict",
        "p-tool-high-impact",
        "p-data-sensitive",
        "p-gpu-spend-limit",
        "p-model-infer-allow",
        "p-mcp-unregistered-deny",
        "p-cross-tenant-deny",
    }
    assert expected.issubset(ids), f"Missing default policies: {expected - ids}"


# ---------------------------------------------------------------------------
# Policy evaluation: default deny
# ---------------------------------------------------------------------------

def test_default_deny_when_no_policy_matches(engine):
    """No matching policy → DENY (default deny via wildcard catch-all)."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="quantum", resource_id="qpu-1", action="run",
    )
    assert result.decision == Decision.DENY
    assert result.policy_id == "p-cross-tenant-deny"  # wildcard catch-all


def test_default_deny_unknown_action(engine):
    """Known resource type but unknown action → DENY."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="delete",
    )
    assert result.decision == Decision.DENY


# ---------------------------------------------------------------------------
# Policy evaluation: specific allow
# ---------------------------------------------------------------------------

def test_model_inference_allowed(engine):
    """model:infer matches p-model-infer-allow → ALLOW."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1-8b", action="infer",
    )
    assert result.decision == Decision.ALLOW
    assert result.policy_id == "p-model-infer-allow"


def test_model_infer_wildcard_action_matches(engine):
    """model:infer:* should match model:infer via prefix wildcard."""
    # p-model-infer-allow has action_pattern "infer" (exact), so model:infer:* wouldn't match it.
    # But _matches("infer", "infer:*") would be False (not prefix, not wildcard).
    # Let's test that action_pattern "infer:*" would match "infer:something".
    store = PolicyStore()
    store.add(Policy(
        policy_id="p-test-infer-prefix",
        name="Test Infer Prefix",
        version="1.0",
        description="test",
        resource_type="model",
        action_pattern="infer:*",
        decision=Decision.ALLOW,
    ))
    eng = PolicyEngine(store=store)
    result = eng.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer:stream",
    )
    assert result.decision == Decision.ALLOW
    assert result.policy_id == "p-test-infer-prefix"


# ---------------------------------------------------------------------------
# Policy evaluation: cross-tenant deny (always wins)
# ---------------------------------------------------------------------------

def test_cross_tenant_access_denied(engine):
    """Resource belonging to another tenant → DENY regardless of other policies."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-a",
        resource_type="model", resource_id="llama-3.1", action="infer",
        resource_tenant_id="org-b",
    )
    assert result.decision == Decision.DENY
    assert result.policy_id == "p-cross-tenant-deny"
    assert "Cross-tenant" in result.reason


def test_same_tenant_not_cross_tenant(engine):
    """Same tenant → cross-tenant policy does not apply."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-a",
        resource_type="model", resource_id="llama-3.1", action="infer",
        resource_tenant_id="org-a",
    )
    assert result.decision == Decision.ALLOW  # falls through to p-model-infer-allow


# ---------------------------------------------------------------------------
# Policy evaluation: budget enforcement
# ---------------------------------------------------------------------------

def test_gpu_spend_within_budget_allowed(engine):
    """Estimated cost within tenant budget → ALLOW."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="gpu", resource_id="gpu-1", action="provision",
        context={"tenant_budget_usd": 100.0, "estimated_cost_usd": 50.0},
    )
    assert result.decision == Decision.ALLOW
    assert result.policy_id == "p-gpu-spend-limit"


def test_gpu_spend_exceeds_budget_denied(engine):
    """Estimated cost exceeding tenant budget → DENY (budget override)."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="gpu", resource_id="gpu-1", action="provision",
        context={"tenant_budget_usd": 10.0, "estimated_cost_usd": 50.0},
    )
    assert result.decision == Decision.DENY
    assert result.policy_id == "p-gpu-spend-limit"
    assert "exceeds tenant budget" in result.reason


# ---------------------------------------------------------------------------
# Policy evaluation: sensitive data deny
# ---------------------------------------------------------------------------

def test_sensitive_data_read_denied(engine):
    """data:read:sensitive → DENY (p-data-sensitive)."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="data", resource_id="customer-records", action="read:sensitive",
    )
    assert result.decision == Decision.DENY
    assert result.policy_id == "p-data-sensitive"
    assert result.risk_level == RiskLevel.CRITICAL


# ---------------------------------------------------------------------------
# Policy evaluation: agent execution restricted
# ---------------------------------------------------------------------------

def test_agent_execute_restricted(engine):
    """agent:execute → RESTRICTED (p-agent-exec-restrict)."""
    result = engine.evaluate(
        actor_id="agent-1", actor_type="agent", tenant_id="org-1",
        resource_type="agent", resource_id="research-agent", action="execute",
    )
    assert result.decision == Decision.RESTRICTED


# ---------------------------------------------------------------------------
# Policy evaluation: tool high-impact requires approval
# ---------------------------------------------------------------------------

def test_tool_high_impact_requires_approval(engine):
    """tool:execute:high_impact → REQUIRE_APPROVAL (p-tool-high-impact)."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="tool", resource_id="delete-db", action="execute:high_impact",
    )
    assert result.decision == Decision.REQUIRE_APPROVAL
    assert result.policy_id == "p-tool-high-impact"
    assert result.requires_approval is True
    assert result.approval_role == "operator"


# ---------------------------------------------------------------------------
# Policy evaluation: MCP unregistered tool deny
# ---------------------------------------------------------------------------

def test_mcp_unregistered_tool_denied(engine):
    """mcp_tool:execute → DENY (p-mcp-unregistered-deny)."""
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="mcp_tool", resource_id="unknown-tool", action="execute",
    )
    assert result.decision == Decision.DENY
    assert result.policy_id == "p-mcp-unregistered-deny"


# ---------------------------------------------------------------------------
# Policy specificity: exact match beats wildcard
# ---------------------------------------------------------------------------

def test_exact_resource_type_beats_wildcard(engine):
    """When both a specific and wildcard policy match, specific wins."""
    # p-cross-tenant-deny has resource_type="*", action_pattern="*"
    # p-model-infer-allow has resource_type="model", action_pattern="infer"
    # For model:infer, both match (cross-tenant only applies if cross_tenant condition)
    # Without cross_tenant context, the more specific p-model-infer-allow wins.
    result = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    assert result.decision == Decision.ALLOW
    assert result.policy_id == "p-model-infer-allow"


# ---------------------------------------------------------------------------
# Policy store: add/get/list/disable
# ---------------------------------------------------------------------------

def test_policy_store_add_get(store):
    """Add a policy, then retrieve it by ID."""
    p = Policy(
        policy_id="p-test-custom",
        name="Custom Test",
        version="1.0",
        description="test",
        resource_type="test",
        action_pattern="do",
        decision=Decision.ALLOW,
    )
    store.add(p)
    fetched = store.get("p-test-custom")
    assert fetched is not None
    assert fetched.policy_id == "p-test-custom"
    assert fetched.decision == Decision.ALLOW


def test_policy_store_get_nonexistent(store):
    """Get a non-existent policy → None."""
    assert store.get("p-does-not-exist") is None


def test_policy_store_list_all_returns_enabled_only(store):
    """list_all returns only enabled policies."""
    all_policies = store.list_all()
    assert all(p.enabled for p in all_policies)


def test_policy_store_disable(store):
    """Disable a policy → it no longer appears in list_all."""
    p = Policy(
        policy_id="p-test-disable",
        name="To Disable",
        version="1.0",
        description="test",
        resource_type="test",
        action_pattern="do",
        decision=Decision.ALLOW,
    )
    store.add(p)
    assert store.disable("p-test-disable") is True
    assert store.get("p-test-disable").enabled is False
    assert "p-test-disable" not in {p.policy_id for p in store.list_all()}


def test_policy_store_disable_nonexistent(store):
    """Disable a non-existent policy → False."""
    assert store.disable("p-does-not-exist") is False


def test_policy_store_list_by_resource_type(store):
    """list_all(resource_type=...) filters by resource type or wildcard."""
    model_policies = store.list_all(resource_type="model")
    assert all(p.resource_type in ("model", "*") for p in model_policies)
    assert any(p.policy_id == "p-model-infer-allow" for p in model_policies)


# ---------------------------------------------------------------------------
# Enforcer: DENY raises PolicyDeniedError
# ---------------------------------------------------------------------------

def test_enforcer_deny_raises(enforcer):
    """enforce() with DENY decision raises PolicyDeniedError."""
    with pytest.raises(PolicyDeniedError) as exc:
        enforcer.enforce(
            actor_id="user-1", actor_type="human", tenant_id="org-1",
            resource_type="data", resource_id="secrets", action="read:sensitive",
        )
    assert "p-data-sensitive" in str(exc.value)
    assert exc.value.result.decision == Decision.DENY


def test_enforcer_deny_raise_on_deny_false(enforcer):
    """enforce() with raise_on_deny=False returns result without raising."""
    result = enforcer.enforce(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="data", resource_id="secrets", action="read:sensitive",
        raise_on_deny=False,
    )
    assert result.decision == Decision.DENY


# ---------------------------------------------------------------------------
# Enforcer: REQUIRE_APPROVAL raises ApprovalRequiredError
# ---------------------------------------------------------------------------

def test_enforcer_require_approval_raises(enforcer):
    """enforce() with REQUIRE_APPROVAL raises ApprovalRequiredError."""
    with pytest.raises(ApprovalRequiredError) as exc:
        enforcer.enforce(
            actor_id="user-1", actor_type="human", tenant_id="org-1",
            resource_type="tool", resource_id="delete-db", action="execute:high_impact",
        )
    assert exc.value.result.approval_role == "operator"
    assert exc.value.result.decision == Decision.REQUIRE_APPROVAL


# ---------------------------------------------------------------------------
# Enforcer: ALLOW returns result
# ---------------------------------------------------------------------------

def test_enforcer_allow_returns_result(enforcer):
    """enforce() with ALLOW returns the PolicyResult without raising."""
    result = enforcer.enforce(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    assert result.decision == Decision.ALLOW


def test_enforcer_restricted_logs_and_returns(enforcer):
    """enforce() with RESTRICTED logs a warning and returns result."""
    result = enforcer.enforce(
        actor_id="agent-1", actor_type="agent", tenant_id="org-1",
        resource_type="agent", resource_id="research-agent", action="execute",
    )
    assert result.decision == Decision.RESTRICTED


# ---------------------------------------------------------------------------
# Audit bus: append-only, query
# ---------------------------------------------------------------------------

def test_audit_bus_append_and_count(store):
    """AuditBus appends events and count() reflects total."""
    bus = AuditBus()
    engine = PolicyEngine(store=store, bus=bus)
    initial = bus.count()
    engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    assert bus.count() == initial + 1


def test_audit_bus_query_by_tenant(store):
    """AuditBus.query filters by tenant_id."""
    bus = AuditBus()
    engine = PolicyEngine(store=store, bus=bus)
    engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-a",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    engine.evaluate(
        actor_id="user-2", actor_type="human", tenant_id="org-b",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    org_a_events = bus.query(tenant_id="org-a")
    assert len(org_a_events) == 1
    assert org_a_events[0]["tenant_id"] == "org-a"


def test_audit_bus_query_by_decision(store):
    """AuditBus.query filters by decision."""
    bus = AuditBus()
    engine = PolicyEngine(store=store, bus=bus)
    engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer",  # ALLOW
    )
    engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="data", resource_id="secrets", action="read:sensitive",  # DENY
    )
    denied = bus.query(decision="DENY")
    assert len(denied) == 1
    assert denied[0]["decision"] == "DENY"


def test_audit_bus_immutable_flag(store):
    """AuditEvent.to_dict excludes _immutable field."""
    bus = get_audit_bus()
    engine = PolicyEngine(store=store)
    engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="llama-3.1", action="infer",
    )
    events = bus.query(tenant_id="org-1")
    assert "_immutable" not in events[0]


# ---------------------------------------------------------------------------
# Module-level singletons
# ---------------------------------------------------------------------------

def test_get_policy_engine_returns_singleton():
    """get_policy_engine() returns the module-level singleton."""
    e1 = get_policy_engine()
    e2 = get_policy_engine()
    assert e1 is e2


def test_get_enforcer_returns_singleton():
    """get_enforcer() returns the module-level singleton."""
    e1 = get_enforcer()
    e2 = get_enforcer()
    assert e1 is e2


def test_get_policy_store_returns_singleton():
    """get_policy_store() returns the module-level singleton."""
    s1 = get_policy_store()
    s2 = get_policy_store()
    assert s1 is s2


def test_get_audit_bus_returns_singleton():
    """get_audit_bus() returns the module-level singleton."""
    b1 = get_audit_bus()
    b2 = get_audit_bus()
    assert b1 is b2


# ---------------------------------------------------------------------------
# Context hash is deterministic
# ---------------------------------------------------------------------------

def test_context_hash_deterministic(engine):
    """Same context → same hash; different context → different hash."""
    r1 = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="m", action="infer",
        context={"k": "v"},
    )
    r2 = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="m", action="infer",
        context={"k": "v"},
    )
    assert r1.context_hash == r2.context_hash

    r3 = engine.evaluate(
        actor_id="user-1", actor_type="human", tenant_id="org-1",
        resource_type="model", resource_id="m", action="infer",
        context={"k": "different"},
    )
    assert r3.context_hash != r1.context_hash
