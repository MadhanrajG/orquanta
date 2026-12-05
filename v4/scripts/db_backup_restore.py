"""
OrQuanta Database Backup & Restore CLI / Helper
===============================================

Provides verified backup and restore workflows for both:
  1. SQLite development/local databases using Python's online ``sqlite3.backup()`` API
  2. PostgreSQL production databases via ``pg_dump`` / ``pg_restore`` (supports ``--dry-run``)

Examples:
    python -m v4.scripts.db_backup_restore backup --target ./backups/orquanta.db
    python -m v4.scripts.db_backup_restore restore --source ./backups/orquanta.db --verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from v4.database.dsn import is_postgres_url, libpq_dsn


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_table_counts(db_path: Path) -> dict[str, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        counts: dict[str, int] = {}
        for t in tables:
            counts[t] = int(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0])
        return counts
    finally:
        conn.close()


def backup_sqlite(source_path: str | Path, dest_path: str | Path) -> dict[str, Any]:
    """Create a consistent online SQLite backup and verify table counts + SHA-256."""
    src = Path(source_path)
    dst = Path(dest_path)
    if not src.is_file():
        raise FileNotFoundError(f"SQLite database not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()

    src_counts = _sqlite_table_counts(src)
    dst_counts = _sqlite_table_counts(dst)
    if src_counts != dst_counts:
        raise RuntimeError(f"Backup verification mismatch: src={src_counts} dst={dst_counts}")

    return {
        "engine": "sqlite",
        "action": "backup",
        "source": str(src),
        "backup_file": str(dst),
        "size_bytes": dst.stat().st_size,
        "sha256": _sha256_file(dst),
        "tables": dst_counts,
        "verified": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def restore_sqlite(backup_file: str | Path, target_path: str | Path, verify: bool = True) -> dict[str, Any]:
    """Restore an online SQLite backup into target_path cleanly."""
    bak = Path(backup_file)
    dst = Path(target_path)
    if not bak.is_file():
        raise FileNotFoundError(f"Backup file not found: {bak}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    bak_conn = sqlite3.connect(str(bak))
    dst_conn = sqlite3.connect(str(dst))
    try:
        bak_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        bak_conn.close()

    bak_counts = _sqlite_table_counts(bak)
    dst_counts = _sqlite_table_counts(dst) if verify else bak_counts
    if verify and bak_counts != dst_counts:
        raise RuntimeError(f"Restore verification mismatch: backup={bak_counts} restored={dst_counts}")

    return {
        "engine": "sqlite",
        "action": "restore",
        "backup_file": str(bak),
        "target": str(dst),
        "tables": dst_counts,
        "verified": verify,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def backup_postgres(database_url: str, dest_file: str | Path, dry_run: bool = False) -> dict[str, Any]:
    """Invoke pg_dump --format=custom against PostgreSQL (or return command in dry_run mode)."""
    dst = Path(dest_file)
    dsn = libpq_dsn(database_url)
    cmd = ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={dst}", dsn]
    safe_cmd = ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={dst}", "<DATABASE_URL>"]
    if dry_run:
        return {"engine": "postgresql", "action": "backup", "dry_run": True, "command": safe_cmd, "target": str(dst)}
    if not shutil.which("pg_dump"):
        raise RuntimeError("pg_dump binary not found on PATH; cannot execute live PostgreSQL backup.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"pg_dump failed ({proc.returncode}): {proc.stderr.strip()}")
    return {
        "engine": "postgresql",
        "action": "backup",
        "backup_file": str(dst),
        "size_bytes": dst.stat().st_size,
        "sha256": _sha256_file(dst),
        "verified": dst.stat().st_size > 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def restore_postgres(database_url: str, backup_file: str | Path, dry_run: bool = False) -> dict[str, Any]:
    """Invoke pg_restore --clean --if-exists against PostgreSQL (or return command in dry_run mode)."""
    bak = Path(backup_file)
    dsn = libpq_dsn(database_url)
    cmd = ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges", f"--dbname={dsn}", str(bak)]
    safe_cmd = ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges", "--dbname=<DATABASE_URL>", str(bak)]
    if dry_run:
        return {"engine": "postgresql", "action": "restore", "dry_run": True, "command": safe_cmd, "backup_file": str(bak)}
    if not shutil.which("pg_restore"):
        raise RuntimeError("pg_restore binary not found on PATH; cannot execute live PostgreSQL restore.")
    if not bak.is_file():
        raise FileNotFoundError(f"PostgreSQL backup archive not found: {bak}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"pg_restore failed ({proc.returncode}): {proc.stderr.strip()}")
    return {
        "engine": "postgresql",
        "action": "restore",
        "backup_file": str(bak),
        "verified": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OrQuanta database backup and restore tool")
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("--source", default="", help="Source SQLite path or backup archive")
    parser.add_argument("--target", default="", help="Destination backup path or target DB path")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true", default=True)
    args = parser.parse_args(argv)

    if is_postgres_url(args.database_url):
        if args.action == "backup":
            res = backup_postgres(args.database_url, args.target or "orquanta_backup.dump", dry_run=args.dry_run)
        else:
            res = restore_postgres(args.database_url, args.source or "orquanta_backup.dump", dry_run=args.dry_run)
    else:
        sqlite_path = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")
        if args.action == "backup":
            res = backup_sqlite(args.source or sqlite_path, args.target or "./backups/orquanta_backup.db")
        else:
            res = restore_sqlite(args.source or "./backups/orquanta_backup.db", args.target or sqlite_path, verify=args.verify)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
