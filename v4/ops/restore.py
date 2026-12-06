"""
OrQuanta  -  Database Restore (fail-closed, idempotent)
=======================================================
Restores a backup produced by v4.ops.backup.

  * PostgreSQL -> pg_restore (custom) or psql (plain SQL).
  * SQLite     -> file copy with a safety pre-restore snapshot.

Safety:
  * Refuses to restore over a non-empty target without RESTORE_CONFIRM=yes,
    and always snapshots the current SQLite file first (fail-safe).
  * Validates the backup file exists and is non-empty before touching the DB.

Usage:
  RESTORE_CONFIRM=yes python -m v4.ops.restore /path/to/orquanta-XXXX.dump
  RESTORE_CONFIRM=yes python -m v4.ops.restore /path/to/orquanta-XXXX.sqlite
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("orquanta.ops.restore")


def _require_confirm() -> None:
    if os.getenv("RESTORE_CONFIRM", "").lower() != "yes":
        raise SystemExit(
            "FATAL: refusing to restore without RESTORE_CONFIRM=yes (destructive operation)."
        )


def _restore_sqlite(backup: Path) -> None:
    db_path = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")
    target = Path(db_path)
    if target.exists() and target.stat().st_size > 0:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        pre = target.with_suffix(f".pre-restore-{ts}.db")
        shutil.copy2(target, pre)
        logger.info(f"[restore] pre-restore snapshot: {pre}")
    shutil.copy2(backup, target)
    logger.info(f"[restore] restored SQLite from {backup} -> {target}")


def _restore_postgres(backup: Path) -> None:
    database_url = os.getenv("DATABASE_URL", "")
    database_url = database_url.replace("postgresql+psycopg2://", "postgresql://")
    database_url = database_url.replace("postgresql+asyncpg://", "postgresql://")
    if backup.suffix == ".dump":
        if shutil.which("pg_restore") is None:
            raise SystemExit("FATAL: pg_restore not found on PATH.")
        cmd = ["pg_restore", "--no-owner", "--dbname", database_url, str(backup)]
    else:
        if shutil.which("psql") is None:
            raise SystemExit("FATAL: psql not found on PATH.")
        cmd = ["psql", "--dbname", database_url, "--file", str(backup)]
    logger.info(f"[restore] running {cmd[0]}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"FATAL: restore failed: {result.stderr[:400]}")
    logger.info("[restore] PostgreSQL restore complete")


def run_restore(backup_path: str) -> None:
    _require_confirm()
    backup = Path(backup_path)
    if not backup.exists() or backup.stat().st_size == 0:
        raise SystemExit(f"FATAL: backup file missing or empty: {backup}")
    database_url = os.getenv("DATABASE_URL", "")
    is_pg = database_url.startswith(("postgresql://", "postgres://", "postgresql+"))
    if is_pg:
        _restore_postgres(backup)
    else:
        if backup.suffix not in (".sqlite", ".db"):
            raise SystemExit("FATAL: SQLite restore requires a .sqlite/.db backup file.")
        _restore_sqlite(backup)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m v4.ops.restore <backup-file>")
    try:
        run_restore(sys.argv[1])
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        logger.critical(f"[restore] unexpected failure: {exc}")
        sys.exit(1)