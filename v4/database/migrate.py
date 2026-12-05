"""Alembic migration runner that honours DATABASE_URL for sync migrations.

Protected ``v4/alembic/env.py`` reads ``sqlalchemy.url`` from ``alembic.ini``.
This runner resolves ``DATABASE_URL`` (normalising ``postgresql+asyncpg://``,
``postgresql://``, ``postgres://`` -> ``postgresql+psycopg2://`` and
``sqlite+aiosqlite://`` -> ``sqlite://``) and applies ``alembic upgrade``
programmatically without modifying ``v4/alembic/env.py`` or logging credentials.

Usage:
    python -m v4.database.migrate
    python -m v4.database.migrate --revision head
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from alembic import command
from alembic.config import Config

from .dsn import is_postgres_url, libpq_dsn

_ROOT_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_INI = _ROOT_DIR / "alembic.ini"


def to_sync_alembic_url(url: str) -> str:
    """Convert any supported runtime DATABASE_URL into a synchronous Alembic URL."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if is_postgres_url(raw):
        base = libpq_dsn(raw)
        if base.startswith("postgres://"):
            base = "postgresql://" + base[len("postgres://"):]
        return re.sub(r"^postgresql://", "postgresql+psycopg2://", base, count=1, flags=re.IGNORECASE)
    if raw.lower().startswith("sqlite+aiosqlite://"):
        return "sqlite://" + raw[len("sqlite+aiosqlite://"):]
    return raw


def run_migrations(
    revision: str = "head",
    database_url: str | None = None,
    ini_path: Path | str = _DEFAULT_INI,
) -> str:
    """Run Alembic upgrade to ``revision`` using sync URL derived from DATABASE_URL."""
    ini = Path(ini_path).resolve()
    if not ini.is_file():
        raise FileNotFoundError(f"alembic.ini not found at {ini}")

    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(_ROOT_DIR / "v4" / "alembic"))
    cfg.set_main_option("prepend_sys_path", str(_ROOT_DIR))

    env_url = database_url if database_url is not None else os.getenv("DATABASE_URL", "")
    sync_url = to_sync_alembic_url(env_url)
    if sync_url:
        cfg.set_main_option("sqlalchemy.url", sync_url)
    else:
        sync_url = cfg.get_main_option("sqlalchemy.url") or ""

    scheme = sync_url.split("://", 1)[0] if "://" in sync_url else "unknown"
    print(f"[migrate] Applying Alembic upgrade '{revision}' (scheme={scheme})")
    command.upgrade(cfg, revision)
    print(f"[migrate] Alembic upgrade '{revision}' complete.")
    return scheme


def main() -> int:
    parser = argparse.ArgumentParser(description="Run OrQuanta Alembic migrations")
    parser.add_argument("--revision", default="head", help="Target Alembic revision (default: head)")
    args = parser.parse_args()
    run_migrations(revision=args.revision)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
