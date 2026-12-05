"""
OrQuanta — Synchronous PostgreSQL Connection Pool
=================================================

Provides a thread-safe ``psycopg2.pool.ThreadedConnectionPool`` manager for
synchronous DB callers (``persistence.py``, ``execution/job_db.py``, Celery
workers, FastAPI startup/admin helpers).

Pooled connections are wrapped in a lightweight proxy whose ``.close()``
returns the connection cleanly to the pool (rolling back any uncommitted
transaction) so existing ``try: ... finally: conn.close()`` call sites require
no structural rewrites.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any

from .dsn import libpq_dsn as _libpq_dsn

logger = logging.getLogger("orquanta.database.pg_pool")

_POOL_LOCK = threading.Lock()
_POOLS: dict[str, Any] = {}


class _PooledConnectionProxy:
    """Delegate attribute access to a psycopg2 connection; close() returns to pool."""

    def __init__(self, pool: Any, conn: Any) -> None:
        object.__setattr__(self, "_pool", pool)
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_returned", False)

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_conn"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_conn"), name, value)

    def close(self) -> None:
        if object.__getattribute__(self, "_returned"):
            return
        object.__setattr__(self, "_returned", True)
        pool = object.__getattribute__(self, "_pool")
        conn = object.__getattribute__(self, "_conn")
        try:
            if not getattr(conn, "closed", 1):
                try:
                    conn.rollback()
                except Exception:
                    pass
                pool.putconn(conn)
            else:
                pool.putconn(conn, close=True)
        except Exception as exc:
            logger.debug("[pg_pool] putconn error: %s", exc)
            try:
                conn.close()
            except Exception:
                pass

    def __enter__(self) -> "_PooledConnectionProxy":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        conn = object.__getattribute__(self, "_conn")
        if exc_type is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        self.close()


def _get_or_create_pool(dsn: str):
    norm_dsn = _libpq_dsn(dsn)
    with _POOL_LOCK:
        pool = _POOLS.get(norm_dsn)
        if pool is not None:
            return pool

        import psycopg2.pool  # type: ignore

        minconn = max(1, int(os.getenv("PG_POOL_MINCONN", "1")))
        maxconn = max(minconn, int(os.getenv("PG_POOL_MAXCONN", "10")))
        pool = psycopg2.pool.ThreadedConnectionPool(
            minconn=minconn,
            maxconn=maxconn,
            dsn=norm_dsn,
            connect_timeout=10,
        )
        _POOLS[norm_dsn] = pool
        logger.info("[pg_pool] Initialized ThreadedConnectionPool (min=%d max=%d)", minconn, maxconn)
        return pool


def get_pooled_connection(dsn: str) -> _PooledConnectionProxy:
    """Acquire a RealDictCursor PostgreSQL connection backed by a shared pool."""
    import psycopg2.extras  # type: ignore

    pool = _get_or_create_pool(dsn)
    conn = pool.getconn()
    # Validate connection health (handle stale server disconnects transparently)
    if getattr(conn, "closed", 1):
        pool.putconn(conn, close=True)
        conn = pool.getconn()
    else:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            conn.rollback()
        except Exception:
            try:
                pool.putconn(conn, close=True)
            except Exception:
                pass
            conn = pool.getconn()

    conn.cursor_factory = psycopg2.extras.RealDictCursor
    conn.autocommit = False
    return _PooledConnectionProxy(pool, conn)


def get_pool_stats() -> dict[str, Any]:
    """Return active sync PostgreSQL pool metrics without exposing credentials."""
    with _POOL_LOCK:
        return {
            "pool_count": len(_POOLS),
            "pools": [
                {
                    "minconn": getattr(p, "minconn", 0),
                    "maxconn": getattr(p, "maxconn", 0),
                    "idle_connections": len(getattr(p, "_pool", [])),
                    "checked_out": len(getattr(p, "_used", {})),
                }
                for p in _POOLS.values()
            ],
        }


def close_all_pools() -> int:
    """Close all pooled PostgreSQL connections cleanly (call during shutdown)."""
    with _POOL_LOCK:
        count = len(_POOLS)
        for pool in _POOLS.values():
            try:
                pool.closeall()
            except Exception as exc:
                logger.debug("[pg_pool] closeall error: %s", exc)
        _POOLS.clear()
        return count
