"""
Shared test helpers for OrQuanta test suite.

Provides a properly isolated Redis blacklist mock fixture that uses
monkeypatch for safe state restoration, preventing cross-test global
state leakage.

Also provides a session-scoped database isolation fixture that patches
ALL database modules to use the same temporary database path as the
conftest.py session-scoped test_database fixture, preventing cross-test
database contamination (e.g. "no such table: users" when modules using
./orquanta_local.db collide with modules patched to the temp DB).

Usage in test modules:

    from v4.tests.test_helpers import mock_redis_blacklist, patch_all_db_modules

    pytestmark = pytest.mark.usefixtures("mock_redis_blacklist", "patch_all_db_modules")

    def test_something(mock_redis_blacklist):
        # Redis blacklist is mocked (available, not blacklisted)
        ...
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock

import pytest


@pytest.fixture
def mock_redis_blacklist(monkeypatch):
    """Provide a mocked Redis blacklist client (available, not blacklisted).

    Uses monkeypatch for safe state restoration. Resets the cached
    _redis_blacklist_client to None first so that _get_redis_blacklist()
    re-evaluates on the next call rather than returning a stale "FAILED"
    sentinel from a previous test.

    Production fail-closed behavior is preserved: this fixture only
    affects tests that explicitly request it.
    """
    import v4.api.middleware.auth as auth_module

    # Reset cache so _get_redis_blacklist() re-evaluates
    monkeypatch.setattr(auth_module, "_redis_blacklist_client", None)

    fake = MagicMock()
    fake.get.return_value = None  # not blacklisted
    monkeypatch.setattr(auth_module, "_redis_blacklist_client", fake)

    yield fake

    # monkeypatch automatically restores the previous value after the test


@pytest.fixture
def mock_redis_blacklist_revoked(monkeypatch):
    """Provide a mocked Redis blacklist client where the token IS blacklisted."""
    import v4.api.middleware.auth as auth_module

    monkeypatch.setattr(auth_module, "_redis_blacklist_client", None)

    fake = MagicMock()
    fake.get.return_value = "revoked"
    monkeypatch.setattr(auth_module, "_redis_blacklist_client", fake)

    yield fake


@pytest.fixture
def mock_redis_unavailable(monkeypatch):
    """Simulate Redis unavailable (fail-closed)."""
    import v4.api.middleware.auth as auth_module

    monkeypatch.setattr(auth_module, "_redis_blacklist_client", None)
    monkeypatch.setattr(auth_module, "_redis_blacklist_client", "FAILED")

    yield


@pytest.fixture
def mock_redis_timeout(monkeypatch):
    """Simulate Redis timeout on get()."""
    import v4.api.middleware.auth as auth_module

    monkeypatch.setattr(auth_module, "_redis_blacklist_client", None)

    fake = MagicMock()
    fake.get.side_effect = TimeoutError("Redis timeout")
    monkeypatch.setattr(auth_module, "_redis_blacklist_client", fake)

    yield fake


@pytest.fixture(scope="function")
def patch_all_db_modules(test_database):
    """Patch ALL database modules to use the same temp DB path as conftest.

    conftest.py's test_database fixture patches only 3 modules
    (auth, api_keys, workspace_persistence). Other database modules
    (persistence, rag_persistence, byok_manager, gateway_db, job_db,
    deployment_store) use the hardcoded default "./orquanta_local.db".
    When tests run together, cross-module DB access fails because some
    modules read/write to the temp DB while others read/write to
    ./orquanta_local.db.

    Other test files may override module-level _DB_FILE during their own
    setup (e.g. test_phase_1_6_7_54_2_regression.py overrides auth._DB_FILE,
    test_phase_1_6_2.py overrides job_db._DB_FILE). This fixture runs before
    EVERY test to reset all modules to the conftest temp DB, preventing
    cross-test contamination.

    Production behaviour is unaffected: this only patches in-memory
    module attributes during the test session.

    Activate via pytestmark in test modules:

        pytestmark = pytest.mark.usefixtures("patch_all_db_modules")
    """
    db_path = test_database

    _DATABASE_URL = f"sqlite:///{db_path}"

    modules = [
        "v4.api.middleware.auth",
        "v4.api.routers.api_keys",
        "v4.database.workspace_persistence",
        "v4.database.persistence",
        "v4.database.rag_persistence",
        "v4.inference.byok_manager",
        "v4.inference.gateway_db",
        "v4.execution.job_db",
        "v4.inference.deployment_store",
    ]

    _saved = {}
    for mod_name in modules:
        try:
            mod = __import__(mod_name, fromlist=["_DB_FILE", "_DATABASE_URL", "_USE_PG", "_redis_blacklist_client", "JWT_SECRET"])
        except ImportError:
            continue
        _saved[mod_name] = {
            "_DB_FILE": getattr(mod, "_DB_FILE", None),
            "_DATABASE_URL": getattr(mod, "_DATABASE_URL", None),
            "_USE_PG": getattr(mod, "_USE_PG", None),
            "JWT_SECRET": getattr(mod, "JWT_SECRET", None),
            "_redis_blacklist_client": getattr(mod, "_redis_blacklist_client", None),
        }
        mod._DB_FILE = db_path
        mod._DATABASE_URL = _DATABASE_URL
        mod._USE_PG = False
        mod.JWT_SECRET = os.environ.get("JWT_SECRET_KEY", "")
        # Provide a non-blacklisted Redis mock so decode_token() doesn't
        # fail-closed on real Redis unavailability after module reload.
        _mock = MagicMock()
        _mock.get.return_value = None
        mod._redis_blacklist_client = _mock

    # Also patch v4.api.main's copy of auth globals, because
    # test_security_2b_2_stage1_jwt.py's fresh_auth_module fixture reloads
    # v4.api.middleware.auth, creating a new module object. v4.api.main's
    # get_current_user still references the OLD function whose __globals__
    # has the old _DB_FILE and JWT_SECRET. Patching only the new module
    # object leaves v4.api.main's stale reference broken, causing 401
    # authentication failures.
    #
    # JWT_SECRET is read from os.environ (not the module) because
    # fresh_auth_module may have reloaded the auth module with an
    # ephemeral secret, making the module's JWT_SECRET unreliable.
    try:
        import v4.api.main as main_mod
        main_globals = main_mod.get_current_user.__globals__
        _saved["v4.api.main"] = {
            "_DB_FILE": main_globals.get("_DB_FILE"),
            "_DATABASE_URL": main_globals.get("_DATABASE_URL"),
            "_USE_PG": main_globals.get("_USE_PG"),
            "JWT_SECRET": os.environ.get("JWT_SECRET_KEY"),
            "_redis_blacklist_client": main_globals.get("_redis_blacklist_client"),
        }
        main_globals["_DB_FILE"] = db_path
        main_globals["_DATABASE_URL"] = _DATABASE_URL
        main_globals["_USE_PG"] = False
        main_globals["JWT_SECRET"] = os.environ.get("JWT_SECRET_KEY", "")
        _main_mock = MagicMock()
        _main_mock.get.return_value = None
        main_globals["_redis_blacklist_client"] = _main_mock
    except Exception:
        pass

    yield

    # Restore original values after each test
    for mod_name, saved in _saved.items():
        if mod_name == "v4.api.main":
            # Restore on the globals dict that was actually patched
            try:
                import v4.api.main as main_mod
                main_globals = main_mod.get_current_user.__globals__
                if saved["_DB_FILE"] is not None:
                    main_globals["_DB_FILE"] = saved["_DB_FILE"]
                if saved["_DATABASE_URL"] is not None:
                    main_globals["_DATABASE_URL"] = saved["_DATABASE_URL"]
                if saved["_USE_PG"] is not None:
                    main_globals["_USE_PG"] = saved["_USE_PG"]
                if saved["JWT_SECRET"] is not None:
                    main_globals["JWT_SECRET"] = saved["JWT_SECRET"]
                if saved["_redis_blacklist_client"] is not None:
                    main_globals["_redis_blacklist_client"] = saved["_redis_blacklist_client"]
            except Exception:
                pass
            continue
        try:
            mod = __import__(mod_name, fromlist=["_DB_FILE"])
        except ImportError:
            continue
        if saved["_DB_FILE"] is not None:
            mod._DB_FILE = saved["_DB_FILE"]
        if saved["_DATABASE_URL"] is not None:
            mod._DATABASE_URL = saved["_DATABASE_URL"]
        if saved["_USE_PG"] is not None:
            mod._USE_PG = saved["_USE_PG"]
        if saved["JWT_SECRET"] is not None:
            mod.JWT_SECRET = saved["JWT_SECRET"]
        if saved["_redis_blacklist_client"] is not None:
            mod._redis_blacklist_client = saved["_redis_blacklist_client"]


def tamper_jwt_signature(token: str, byte_index: int = 0) -> str:
    """Return ``token`` with one bit of the *decoded* signature flipped.

    Mutating the last Base64URL character is unreliable: for a 32-byte HS256
    signature the final character carries two padding bits that decoders
    ignore, so ~6% of such "tampered" tokens decode to identical bytes and
    still verify. Flipping a bit in the decoded bytes guarantees a different
    signature, which this helper asserts before returning.
    """
    import base64

    header, payload, sig = token.split(".")
    raw = bytearray(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)))
    original = bytes(raw)
    raw[byte_index] ^= 0x01
    assert bytes(raw) != original
    new_sig = base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode()
    return f"{header}.{payload}.{new_sig}"


def alembic_config(sqlalchemy_url: str | None = None):
    """Alembic Config using absolute paths (independent of the working directory)."""
    from alembic.config import Config

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "v4", "alembic"))
    cfg.set_main_option("prepend_sys_path", root)
    if sqlalchemy_url:
        cfg.set_main_option("sqlalchemy.url", sqlalchemy_url)
    return cfg


def integration_required() -> bool:
    """True when CI demands live services: unavailable => fail, never skip."""
    return os.getenv("ORQUANTA_REQUIRE_INTEGRATION", "").lower() in ("1", "true", "yes")


def redact_url(url: str) -> str:
    import re as _re
    return _re.sub(r"(://[^:/@]+:)[^@]+@", r"\1****@", url or "")
