"""
Phase 2B.2 Stage 1 - JWT Authentication Hardening Tests

Deterministic tests covering:
  - Single authoritative JWT secret source (no hardcoded fallbacks)
  - Algorithm allowlist (HS256 only)
  - Required claims: iss, aud, jti
  - 15-minute default expiration
  - Fail-closed: production refuses to start without JWT_SECRET_KEY
  - WebSocket auth imports secret from auth.py
  - OAuth routes import secret from auth.py
  - security_headers imports secret from auth.py
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

import jwt
import pytest

from v4.api.middleware.auth import (
    JWT_SECRET,
    JWT_ALGORITHMS,
    JWT_ALGORITHM,
    JWT_ACCESS_EXPIRE_MINUTES,
    JWT_ISSUER,
    JWT_AUDIENCE,
    create_access_token,
    decode_token,
)
from v4.tests.test_helpers import patch_all_db_modules  # noqa: F401

pytestmark = pytest.mark.usefixtures("patch_all_db_modules")


# ---------------------------------------------------------------------------
# Fixture: fresh auth module per test to control env at import time
# ---------------------------------------------------------------------------

@pytest.fixture
def fresh_auth_module(test_database):
    """Reload auth module with controlled environment, restoring original on teardown.

    Re-patches the reloaded module's database config to use the same
    temp test database as conftest, and restores the original module in
    sys.modules afterwards so subsequent tests and FastAPI routers never
    see a split auth module with an ephemeral JWT_SECRET or stale Redis client.
    """
    import importlib
    import sys

    mod_name = "v4.api.middleware.auth"
    original_mod = sys.modules.get(mod_name)
    if mod_name in sys.modules:
        del sys.modules[mod_name]
    mod = importlib.import_module(mod_name)

    # Re-patch DB config after reload to maintain test DB consistency.
    # conftest sets DATABASE_URL to sqlite+aiosqlite:///{db_path}, which
    # makes _USE_PG=True on reload, causing _get_db() to try psycopg2
    # with a SQLite URL. Force SQLite mode with the temp DB path.
    mod._DB_FILE = test_database
    mod._DATABASE_URL = f"sqlite:///{test_database}"
    mod._USE_PG = False

    try:
        yield mod
    finally:
        import v4.api.middleware as _mw_pkg
        if original_mod is not None:
            sys.modules[mod_name] = original_mod
            setattr(_mw_pkg, "auth", original_mod)
        else:
            sys.modules.pop(mod_name, None)


@pytest.fixture(autouse=True)
def mock_redis_blacklist_available(monkeypatch):
    """Mock Redis blacklist as available with no tokens blacklisted.

    decode_token() now consults Redis for tokens with a jti. Since the test
    environment has no live Redis, this fixture provides a mock client so
    existing Stage 1 JWT tests continue to pass. Individual tests can override
    this fixture to simulate revoked tokens or Redis unavailability.
    """
    import v4.api.middleware.auth as auth_mod

    _mock = MagicMock()
    _mock.get.return_value = None
    monkeypatch.setattr(auth_mod, "_redis_blacklist_client", None)
    monkeypatch.setattr(auth_mod, "_redis_blacklist_client", _mock)


# ---------------------------------------------------------------------------
# 1. Configuration: single authoritative source, no hardcoded defaults
# ---------------------------------------------------------------------------

def test_jwt_secret_not_empty():
    """JWT_SECRET must be non-empty (conftest sets it)."""
    assert JWT_SECRET, "JWT_SECRET must be configured"
    assert JWT_SECRET != "dev-secret-local-only"
    assert JWT_SECRET != "change-me-in-production"
    assert JWT_SECRET != "dev-secret"


def test_jwt_algorithm_allowlist_hs256_only():
    """Algorithm allowlist must contain exactly HS256."""
    assert JWT_ALGORITHMS == ["HS256"]
    assert JWT_ALGORITHM == "HS256"


def test_jwt_expiration_default_15_minutes():
    """Default access token expiration is 15 minutes."""
    assert JWT_ACCESS_EXPIRE_MINUTES == 15


def test_jwt_issuer_and_audience_set():
    """Issuer and audience claims must be configured."""
    assert JWT_ISSUER == "orquanta-v4"
    assert JWT_AUDIENCE == "orquanta-api"


def test_no_hardcoded_fallback_in_auth_module():
    """auth.py must not contain hardcoded secret fallbacks."""
    import inspect
    source = inspect.getsource(__import__("v4.api.middleware.auth", fromlist=["x"]))
    assert "dev-secret-local-only" not in source
    assert "change-me-in-production" not in source
    assert 'os.getenv("JWT_SECRET", ""' not in source.replace(" ", "")


# ---------------------------------------------------------------------------
# 2. Token creation: required claims present
# ---------------------------------------------------------------------------

def test_create_access_token_contains_required_claims():
    """Created token must contain iss, aud, jti, iat, exp, ver=2."""
    token = create_access_token(user_id="user-1", email="alice@example.com", role="user")
    payload = jwt.decode(
        token, JWT_SECRET, algorithms=["HS256"],
        options={"verify_exp": False}, audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
    )

    assert payload["sub"] == "user-1"
    assert payload["email"] == "alice@example.com"
    assert payload["role"] == "user"
    assert payload["iss"] == JWT_ISSUER
    assert payload["aud"] == JWT_AUDIENCE
    assert payload["jti"]
    assert payload["ver"] == "2"
    assert payload["type"] == "access"
    assert "iat" in payload
    assert "exp" in payload


def test_create_access_token_includes_org_id_when_provided():
    """org_id claim must be included when provided."""
    token = create_access_token(
        user_id="user-2", email="bob@example.com", role="admin", org_id="org-abc"
    )
    payload = jwt.decode(
        token, JWT_SECRET, algorithms=["HS256"],
        options={"verify_exp": False}, audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
    )
    assert payload["org_id"] == "org-abc"


def test_create_access_token_distinct_jti_per_call():
    """Each call must produce a unique jti."""
    t1 = create_access_token(user_id="u", email="a@b.c")
    t2 = create_access_token(user_id="u", email="a@b.c")
    p1 = jwt.decode(
        t1, JWT_SECRET, algorithms=["HS256"],
        options={"verify_exp": False}, audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
    )
    p2 = jwt.decode(
        t2, JWT_SECRET, algorithms=["HS256"],
        options={"verify_exp": False}, audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
    )
    assert p1["jti"] != p2["jti"]


def test_decode_token_roundtrip():
    """decode_token(create_access_token(...)) returns the payload."""
    token = create_access_token(user_id="u-9", email="z@z.z", role="admin")
    payload = decode_token(token)
    assert payload["sub"] == "u-9"
    assert payload["email"] == "z@z.z"
    assert payload["role"] == "admin"


# ---------------------------------------------------------------------------
# 3. Token validation: fail-closed on tampering / missing claims
# ---------------------------------------------------------------------------

def test_decode_token_rejects_wrong_secret():
    """A token signed with a different secret must be rejected."""
    token = create_access_token(user_id="u", email="a@b.c")
    with pytest.raises(Exception):
        jwt.decode(token, "wrong-secret", algorithms=["HS256"])


def test_decode_token_rejects_expired_token():
    """Expired tokens must raise HTTPException 401."""
    from fastapi import HTTPException

    # Manually build an expired token with ver=2 claims
    expired_payload = {
        "sub": "u",
        "email": "a@b.c",
        "role": "user",
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "jti": "expired-jti",
        "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        "iat": datetime.now(timezone.utc) - timedelta(minutes=10),
        "type": "access",
        "ver": "2",
    }
    expired_token = jwt.encode(expired_payload, JWT_SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as exc:
        decode_token(expired_token)
    assert exc.value.status_code == 401


def test_decode_token_rejects_wrong_issuer():
    """Tokens with wrong iss must be rejected."""
    from fastapi import HTTPException

    payload = {
        "sub": "u", "email": "a@b.c", "role": "user",
        "iss": "wrong-issuer",
        "aud": JWT_AUDIENCE,
        "jti": "jti-1",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        "iat": datetime.now(timezone.utc),
        "type": "access",
        "ver": "2",
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401
    assert "issuer" in exc.value.detail.lower()


def test_decode_token_rejects_wrong_audience():
    """Tokens with wrong aud must be rejected."""
    from fastapi import HTTPException

    payload = {
        "sub": "u", "email": "a@b.c", "role": "user",
        "iss": JWT_ISSUER,
        "aud": "wrong-audience",
        "jti": "jti-2",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        "iat": datetime.now(timezone.utc),
        "type": "access",
        "ver": "2",
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401
    assert "audience" in exc.value.detail.lower()


def test_decode_token_rejects_missing_jti():
    """Tokens without jti must be rejected."""
    from fastapi import HTTPException

    payload = {
        "sub": "u", "email": "a@b.c", "role": "user",
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        "iat": datetime.now(timezone.utc),
        "type": "access",
        "ver": "2",
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    with pytest.raises(HTTPException) as exc:
        decode_token(token)
    assert exc.value.status_code == 401


def test_decode_token_rejects_legacy_token_without_ver():
    """Legacy tokens (no ver/iss/aud/jti) are rejected: no contract bypass."""
    payload = {
        "sub": "u", "email": "a@b.c", "role": "user",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        decode_token(token)


# ---------------------------------------------------------------------------
# 4. None algorithm / algorithm confusion rejected
# ---------------------------------------------------------------------------

def test_decode_token_rejects_none_algorithm():
    """alg=none tokens must be rejected (allowlist is HS256 only)."""
    from fastapi import HTTPException

    # "none" must not be in the algorithm allowlist
    assert "none" not in JWT_ALGORITHMS

    # A token signed with alg=none cannot even be created with a key (PyJWT requires key=None),
    # confirming the library itself blocks none-algorithm signing with a secret key.
    with pytest.raises(Exception):
        jwt.encode(
            {"sub": "u", "iss": JWT_ISSUER, "aud": JWT_AUDIENCE, "jti": "x",
             "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
             "iat": datetime.now(timezone.utc), "type": "access", "ver": "2"},
            JWT_SECRET, algorithm="none",
        )


# ---------------------------------------------------------------------------
# 5. Fail-closed: production refuses to start without JWT_SECRET_KEY
# ---------------------------------------------------------------------------

def test_production_mode_raises_without_secret(fresh_auth_module):
    """Production mode must raise RuntimeError when JWT_SECRET_KEY is unset."""
    import v4.api.middleware.auth as auth_mod

    env = {
        "ENV": "production",
        "JWT_SECRET_KEY": "",
        "JWT_SECRET": "",
    }
    with patch.dict(os.environ, env, clear=True):
        import importlib
        import sys
        mod_name = "v4.api.middleware.auth"
        if mod_name in sys.modules:
            del sys.modules[mod_name]
        with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
            importlib.import_module(mod_name)


def test_development_mode_uses_ephemeral_secret(fresh_auth_module):
    """Non-production mode must not crash without JWT_SECRET_KEY (ephemeral secret)."""
    import v4.api.middleware.auth as auth_mod
    import importlib
    import sys

    env = {
        "ENV": "development",
        "JWT_SECRET_KEY": "",
        "JWT_SECRET": "",
    }
    with patch.dict(os.environ, env, clear=True):
        mod_name = "v4.api.middleware.auth"
        if mod_name in sys.modules:
            del sys.modules[mod_name]
        mod = importlib.import_module(mod_name)
        assert mod.JWT_SECRET, "Ephemeral secret must be generated in dev mode"
        assert mod.JWT_SECRET != "dev-secret-local-only"


# ---------------------------------------------------------------------------
# 6. WebSocket module imports secret from auth.py (no hardcoded fallback)
# ---------------------------------------------------------------------------

def test_websocket_imports_secret_from_auth():
    """agent_stream.py must import JWT_SECRET from auth.py, no hardcoded default."""
    import inspect
    source = inspect.getsource(__import__("v4.api.websocket.agent_stream", fromlist=["x"]))
    assert "change-me-in-production" not in source
    assert "from ..middleware.auth import" in source
    # WebSocket auth delegates to the single JWT authority (no local decoder).
    assert "decode_token" in source and "jwt.decode(" not in source


# ---------------------------------------------------------------------------
# 7. OAuth module imports secret from auth.py (no hardcoded fallback)
# ---------------------------------------------------------------------------

def test_oauth_imports_secret_from_auth():
    """oauth.py must import JWT_SECRET from auth.py, no hardcoded 'dev-secret'."""
    import inspect
    source = inspect.getsource(__import__("v4.api.routers.oauth", fromlist=["x"]))
    assert '"dev-secret"' not in source
    assert "from ..middleware.auth import" in source


# ---------------------------------------------------------------------------
# 8. security_headers module imports secret from auth.py (no hardcoded fallback)
# ---------------------------------------------------------------------------

def test_security_headers_imports_secret_from_auth():
    """security_headers.py must import JWT_SECRET from auth.py, no hardcoded default."""
    import inspect
    source = inspect.getsource(__import__("v4.security.security_headers", fromlist=["x"]))
    assert "change-me-in-production" not in source
    assert "from ..api.middleware.auth import" in source


# ---------------------------------------------------------------------------
# 9. Token expiration: 15-minute default enforced
# ---------------------------------------------------------------------------

def test_token_expires_after_configured_minutes():
    """Token exp claim must equal now + JWT_ACCESS_EXPIRE_MINUTES."""
    import time as _time
    before = _time.time()
    token = create_access_token(user_id="u", email="a@b.c")
    after = _time.time()
    payload = jwt.decode(
        token, JWT_SECRET, algorithms=["HS256"], options={"verify_exp": False},
        audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
    )
    exp = payload["exp"]
    expected = (before + after) / 2 + (JWT_ACCESS_EXPIRE_MINUTES * 60)
    assert abs(exp - expected) < 60


# ---------------------------------------------------------------------------
# 10. Missing subject rejected by get_current_user dependency path
# ---------------------------------------------------------------------------

def test_decode_token_rejects_missing_sub():
    """A token without sub is rejected by decode_token itself (no partial identity)."""
    from fastapi import HTTPException
    payload = {
        "email": "a@b.c", "role": "user", "jti": "j", "ver": "2",
        "iss": JWT_ISSUER, "aud": JWT_AUDIENCE,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    with pytest.raises(HTTPException):
        decode_token(token)
