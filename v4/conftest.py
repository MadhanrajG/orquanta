"""
Session-wide test isolation for OrQuanta (loaded before v4/tests/conftest.py).

1. Hermetic SQLite: every module that falls back to a local SQLite file reads
   ORQUANTA_SQLITE_PATH / SELF_IMPROVEMENT_DB. Point them at a throwaway
   directory *before* any application module is imported, so the test suite
   can never create or modify owner databases in the working tree.
2. Module-global hygiene: several tests assign module globals directly
   (e.g. tasks.PIPELINE_MOCK = False) without restoring them, which made the
   suite order-dependent (a reversed run hung in test_job_lifecycle because
   the real provisioning path was taken). Snapshot and restore those globals
   around every test.
"""
import importlib
import os
import sys
import tempfile

import pytest

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="orquanta_pytest_")
os.environ["ORQUANTA_SQLITE_PATH"] = os.path.join(_TEST_DATA_DIR, "orquanta_local.db")
os.environ["SELF_IMPROVEMENT_DB"] = os.path.join(_TEST_DATA_DIR, "self_improvement.db")

# Test isolation: JWT revocation must never fail-closed on an absent Redis in
# tests. Install an in-memory no-op blacklist so decode_token() succeeds without
# a live Redis (auth._check_token_revoked otherwise raises 401 "Authentication
# service unavailable" once the reconnect window is exhausted). This mocks the
# revocation store only; it does not weaken any assertion. Installed lazily in
# the autouse fixture below (env is configured by v4/tests/conftest.py first).
def _install_inmemory_blacklist() -> None:
    try:
        import v4.api.middleware.auth as _auth_mod

        class _InMemoryBlacklist:
            def get(self, *a, **k):
                return None

            def setex(self, *a, **k):
                return True

            def ping(self, *a, **k):
                return True

        _auth_mod._redis_blacklist_client = _InMemoryBlacklist()
        _auth_mod._redis_blacklist_failed_at = None
    except Exception:
        pass

# (module, attribute) pairs that tests mutate in place.
_GUARDED_GLOBALS = [
    ("v4.execution.tasks", "PIPELINE_MOCK"),
    ("v4.execution.tasks", "HEARTBEAT_INTERVAL_S"),
    ("v4.inference.gateway", "USE_REAL_INFERENCE"),
    ("v4.inference.gateway", "GROQ_API_KEY"),
    ("v4.api.middleware.auth", "_redis_blacklist_client"),
    ("v4.api.middleware.auth", "_redis_blacklist_failed_at"),
]

_MISSING = object()


@pytest.fixture(autouse=True)
def _restore_module_globals():
    # Force the in-memory blacklist before every test so JWT revocation never
    # fails closed on an absent Redis, regardless of prior test ordering.
    _install_inmemory_blacklist()
    saved = []
    for mod_name, attr in _GUARDED_GLOBALS:
        mod = sys.modules.get(mod_name)
        if mod is None:
            try:
                mod = importlib.import_module(mod_name)
            except Exception:
                continue
        saved.append((mod, attr, getattr(mod, attr, _MISSING)))
    yield
    for mod, attr, value in saved:
        if value is _MISSING:
            if hasattr(mod, attr):
                delattr(mod, attr)
        else:
            setattr(mod, attr, value)
