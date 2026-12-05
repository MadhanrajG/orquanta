"""
OrQuanta Test Configuration
=============================
Patches DATABASE_URL to use SQLite in-memory so tests run without
a live PostgreSQL instance. Also mocks Stripe, Redis, and cloud providers.
"""
import os
import shutil
import tempfile
import pytest

# ── Override DB to in-memory SQLite BEFORE any module imports ─────────────────
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./orquanta_test.db")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-pytest-only-32bytes!!")
os.environ.setdefault("JWT_ALGORITHM", "HS256")
os.environ.setdefault("JWT_EXPIRE_MINUTES", "60")
os.environ.setdefault("ENV", "test")
os.environ.setdefault("USE_REAL_PROVIDERS", "false")
os.environ.setdefault("ORQUANTA_DEMO_MODE", "false")
os.environ.setdefault("STRIPE_SECRET_KEY", "")  # Disable billing
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-pass")


def _make_temp_db() -> tuple[str, str]:
    """Create a temp SQLite DB, migrate to head, return (tmpdir, db_path)."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    from alembic.config import Config
    from alembic import command

    tmpdir = tempfile.mkdtemp(prefix="orquanta_test_")
    db_path = os.path.join(tmpdir, "test.db")

    # Use absolute path to alembic.ini to work from any working directory
    alembic_ini_path = os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini")
    cfg = Config(alembic_ini_path)
    
    # Override paths to be absolute so they work regardless of CWD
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


@pytest.fixture(scope="session", autouse=True)
def test_database():
    """Create a temp SQLite DB with migrations applied for all tests."""
    tmpdir, db_path = _make_temp_db()
    # Override the DATABASE_URL to use our temp DB
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    # Patch modules that read DATABASE_URL at import time
    _patch_module_db("v4.api.middleware.auth", db_path)
    _patch_module_db("v4.api.routers.api_keys", db_path)
    _patch_module_db("v4.database.workspace_persistence", db_path)
    _patch_module_db("v4.database.persistence", db_path)
    yield db_path
    # Cleanup
    shutil.rmtree(tmpdir, ignore_errors=True)


def pytest_configure(config):
    """Ensure test environment is clean."""
    import pathlib
    for db_file in ("orquanta_test.db", "orquanta.db"):
        p = pathlib.Path(db_file)
        if p.exists():
            p.unlink()
