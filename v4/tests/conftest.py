"""
OrQuanta Test Configuration
=============================
Patches DATABASE_URL to use SQLite in-memory so tests run without
a live PostgreSQL instance. Also mocks Stripe, Redis, and cloud providers.
"""
import os
import shutil
import tempfile
import sys

# ── Create temp DB and patch modules BEFORE any test imports ──────────────────
# This runs when conftest.py is imported by pytest (before test collection)

# Add project root to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

# Override DB to in-memory SQLite BEFORE any module imports
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./orquanta_test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-pytest-only-32bytes!!")
os.environ.setdefault("JWT_ALGORITHM", "HS256")
os.environ.setdefault("JWT_EXPIRE_MINUTES", "60")
os.environ.setdefault("ENV", "test")
os.environ.setdefault("USE_REAL_PROVIDERS", "false")
os.environ.setdefault("ORQUANTA_DEMO_MODE", "false")
os.environ.setdefault("STRIPE_SECRET_KEY", "")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-pass")


def _make_temp_db() -> tuple[str, str]:
    """Create a temp SQLite DB, migrate to head, return (tmpdir, db_path)."""
    from alembic.config import Config
    from alembic import command

    tmpdir = tempfile.mkdtemp(prefix="orquanta_test_")
    db_path = os.path.join(tmpdir, "test.db")

    alembic_ini_path = os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
    cfg = Config(alembic_ini_path)
    project_root = os.path.dirname(alembic_ini_path)
    cfg.set_main_option("script_location", os.path.join(project_root, "v4", "alembic"))
    cfg.set_main_option("prepend_sys_path", project_root)
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    return tmpdir, db_path


def _patch_module_db(module_name: str, db_path: str):
    """Patch a module's database config to use the test database."""
    module = __import__(module_name, fromlist=["_DATABASE_URL", "_USE_PG", "_DB_FILE"])
    module._DATABASE_URL = f"sqlite:///{db_path}"
    module._USE_PG = False
    module._DB_FILE = db_path


# Create temp DB and patch modules immediately (before test collection)
_tmpdir, _db_path = _make_temp_db()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_db_path}"

# Patch ALL modules that read DATABASE_URL at import time
_patch_module_db("v4.api.middleware.auth", _db_path)
_patch_module_db("v4.api.routers.api_keys", _db_path)
_patch_module_db("v4.database.workspace_persistence", _db_path)
_patch_module_db("v4.database.persistence", _db_path)
_patch_module_db("v4.database.rag_persistence", _db_path)
_patch_module_db("v4.inference.byok_manager", _db_path)
_patch_module_db("v4.inference.gateway_db", _db_path)
_patch_module_db("v4.execution.job_db", _db_path)
_patch_module_db("v4.inference.deployment_store", _db_path)


import pytest


@pytest.fixture(scope="session", autouse=True)
def test_database():
    """Provide the temp DB path to tests (already created and migrated)."""
    yield _db_path
    # Cleanup at session end
    shutil.rmtree(_tmpdir, ignore_errors=True)


def pytest_configure(config):
    """Ensure test environment is clean."""
    import pathlib
    for db_file in ("orquanta_test.db", "orquanta.db"):
        p = pathlib.Path(db_file)
        if p.exists():
            p.unlink()