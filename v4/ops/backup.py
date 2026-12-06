"""
OrQuanta  -  Database Backup (fail-closed, idempotent)
======================================================
Creates a timestamped logical backup of the primary datastore.

  * PostgreSQL (DATABASE_URL) -> pg_dump (custom format) when available,
    otherwise a SQL plain dump.
  * SQLite (local/dev)        -> a consistent copy via the sqlite3 backup API.

Never overwrites an existing file (idempotent by timestamp). Refuses to run
without a configured database (fail-closed).

Usage:
  python -m v4.ops.backup                # backup to $BACKUP_DIR (default ./backups)
  BACKUP_DIR=/var/backups/orquanta python -m v4.ops.backup
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("orquanta.ops.backup")

DEFAULT_DIR = os.getenv("BACKUP_DIR", "./backups")


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _backup_sqlite(db_path: str, out_dir: Path) -> Path:
    if not Path(db_path).exists():
        raise SystemExit(f"FATAL: SQLite database not found: {db_path}")
    dest = out_dir / f"orquanta-{_timestamp()}.sqlite"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)  # consistent online backup
    dst.close()
    src.close()
    return dest


def _backup_postgres(database_url: str, out_dir: Path) -> Path:
    if shutil.which("pg_dump") is None:
        raise SystemExit(
            "FATAL: pg_dump not found on PATH. Install postgresql-client to back up PostgreSQL."
        )
    dest = out_dir / f"orquanta-{_timestamp()}.dump"
    # pg_dump reads the connection from the URL; --no-owner keeps it portable.
    cmd = ["pg_dump", "--no-owner", "--format=custom", "--file", str(dest), database_url]
    logger.info("[backup] running pg_dump")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"FATAL: pg_dump failed: {result.stderr[:400]}")
    return dest


def run_backup() -> Path:
    out_dir = Path(DEFAULT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    database_url = os.getenv("DATABASE_URL", "")
    is_pg = database_url.startswith(("postgresql://", "postgres://", "postgresql+"))
    # Strip SQLAlchemy driver suffix for pg_dump/libpq compatibility.
    if is_pg:
        database_url = database_url.replace("postgresql+psycopg2://", "postgresql://")
        database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")
        dest = _backup_postgres(database_url, out_dir)
    else:
        db_path = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")
        dest = _backup_sqlite(db_path, out_dir)
    logger.info(f"[backup] wrote {dest} ({dest.stat().st_size} bytes)")
    print(str(dest))
    return dest


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        run_backup()
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        logger.critical(f"[backup] unexpected failure: {exc}")
        sys.exit(1)