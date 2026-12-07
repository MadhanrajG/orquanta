"""OrQuanta 2.0 — Staging Infrastructure Preflight & Live Round-Trip Verifier.

Validates:
1. PostgreSQL reachability, Alembic schema readiness, durable `jobs` + `audit_log` persistence.
2. Redis reachability, read/write/delete sanity, and Celery broker health.
3. Optional live Celery worker ping and task/outbox round-trip when a worker is attached.

Exits non-zero cleanly (code 2) with exact remediation commands when required backing
services are absent on the host. Never fabricates passing infrastructure checks.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from typing import Any


def _redact(url: str) -> str:
    if "@" in url and "://" in url:
        scheme, rest = url.split("://", 1)
        creds, host = rest.rsplit("@", 1)
        user = creds.split(":", 1)[0]
        return f"{scheme}://{user}:***@{host}"
    return url


def check_postgres(pg_url: str) -> dict[str, Any]:
    if not pg_url:
        return {"ok": False, "error": "DATABASE_URL / POSTGRES_TEST_URL not set"}
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(pg_url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT version()")).scalar()
            tables = [
                row[0]
                for row in conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).fetchall()
            ]
        engine.dispose()
        return {"ok": True, "url": _redact(pg_url), "version": str(ver)[:80], "tables": sorted(tables)}
    except Exception as exc:
        return {"ok": False, "url": _redact(pg_url), "error": str(exc)}


def check_redis(redis_url: str) -> dict[str, Any]:
    if not redis_url:
        return {"ok": False, "error": "REDIS_URL / REDIS_TEST_URL not set"}
    try:
        import redis as redis_lib

        client = redis_lib.from_url(redis_url, socket_connect_timeout=5, socket_timeout=5)
        pong = client.ping()
        probe_key = f"orquanta:staging:probe:{uuid.uuid4().hex}"
        client.setex(probe_key, 15, "ok")
        val = client.get(probe_key)
        client.delete(probe_key)
        return {
            "ok": bool(pong and val == b"ok"),
            "url": _redact(redis_url),
            "ping": pong,
        }
    except Exception as exc:
        return {"ok": False, "url": _redact(redis_url), "error": str(exc)}


def check_celery(timeout: int = 5) -> dict[str, Any]:
    try:
        from v4.execution.celery_app import celery_app

        insp = celery_app.control.inspect(timeout=timeout)
        pong = insp.ping() or {}
        if not pong:
            return {"ok": False, "workers": [], "error": "No live Celery workers responded to inspect.ping()"}
        return {"ok": True, "workers": sorted(pong.keys())}
    except Exception as exc:
        return {"ok": False, "workers": [], "error": str(exc)}


def run_alembic_and_roundtrip(pg_url: str, skip_celery: bool, timeout: int) -> dict[str, Any]:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    os.environ["DATABASE_URL"] = pg_url
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url, pool_pre_ping=True)
    with engine.connect() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).fetchall()
        }
    engine.dispose()

    required_tables = {"jobs", "job_events", "outbox_events", "audit_log", "users", "organizations", "metering_ledger", "wizard_sessions"}
    missing = sorted(required_tables - tables)
    result: dict[str, Any] = {
        "alembic_head": True,
        "missing_tables": missing,
    }
    if missing:
        result["ok"] = False
        return result

    from datetime import datetime, timezone
    from v4.execution import job_db

    # Patch job_db to use the PostgreSQL URL for this roundtrip
    job_db.DATABASE_URL = pg_url
    job_db.USE_PG = True

    org_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    idem = f"staging-probe-{uuid.uuid4().hex}"
    now = datetime.now(timezone.utc).isoformat()

    conn = job_db._get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO organizations
               (id, name, slug, plan, daily_budget_usd, monthly_quota_usd, is_active, created_at, updated_at)
               VALUES (%s, %s, %s, 'pro', 5000.0, 50000.0, TRUE, %s, %s)
               ON CONFLICT (id) DO NOTHING""",
            (org_id, "Staging Probe Org", f"staging-{org_id[:8]}", now, now),
        )
        cur.execute(
            """INSERT INTO users
               (id, organization_id, email, hashed_password, name, role, is_active, created_at, updated_at)
               VALUES (%s, %s, %s, 'staging-probe', 'Staging Probe', 'user', TRUE, %s, %s)
               ON CONFLICT (id) DO NOTHING""",
            (user_id, org_id, f"probe-{user_id[:8]}@orquanta.local", now, now),
        )
        conn.commit()
    finally:
        conn.close()

    job = job_db.create_job(
        intent="Staging infrastructure verification probe",
        gpu_type="CPU",
        gpu_count=1,
        user_id=user_id,
        organization_id=org_id,
        script="print('ORQUANTA_STAGING_CPU_OK')",
        provider="local",
        max_cost_usd=0.0,
        idempotency_key=idem,
        metadata={"staging_probe": True, "correlation_id": idem},
    )
    audit_id = job_db.write_audit_entry(
        organization_id=org_id,
        job_id=job["id"],
        agent_name="staging_verifier",
        action="staging.probe",
        reasoning="Verify live PostgreSQL jobs + audit_log write roundtrip",
        payload={"probe": True, "correlation_id": idem},
        outcome="success",
        safety_approved=True,
    )
    fetched = job_db.get_job(job["id"], organization_id=org_id)
    result["pg_job_roundtrip"] = bool(fetched and fetched["id"] == job["id"] and audit_id)

    celery_cpu_ok = True
    if not skip_celery:
        from v4.execution.reconciler import flush_outbox
        from v4.execution.tasks import execute_gpu_job

        outbox_res = flush_outbox.apply_async(queue="orquanta.ops").get(timeout=timeout)
        result["celery_outbox_task"] = outbox_res

        exec_res = execute_gpu_job.apply_async(
            kwargs={
                "job_id": job["id"],
                "intent": job["intent"],
                "gpu_type": "CPU",
                "gpu_count": 1,
                "script": "print('ORQUANTA_STAGING_CPU_OK')",
                "provider_preference": "local",
                "max_cost_usd": 0.0,
                "max_runtime_minutes": 5.0,
                "tags": {"correlation_id": idem},
            },
            queue="orquanta.jobs",
        ).get(timeout=timeout)
        after = job_db.get_job(job["id"], organization_id=org_id)
        celery_cpu_ok = bool(exec_res.get("status") == "completed" and after and after.get("status") == "completed")
        result["celery_cpu_job_roundtrip"] = {"task_result": exec_res, "db_status": after.get("status") if after else None}

    # Clean probe rows in FK-safe order
    conn = job_db._get_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM audit_log WHERE job_id = %s", (job["id"],))
        cur.execute("DELETE FROM job_events WHERE job_id = %s", (job["id"],))
        cur.execute("DELETE FROM jobs WHERE id = %s", (job["id"],))
        cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
        cur.execute("DELETE FROM organizations WHERE id = %s", (org_id,))
        conn.commit()
    finally:
        conn.close()

    result["ok"] = bool(result["pg_job_roundtrip"] and celery_cpu_ok)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify OrQuanta PostgreSQL + Redis + Celery staging stack.")
    parser.add_argument(
        "--postgres-url",
        default=os.getenv("POSTGRES_TEST_URL") or os.getenv("DATABASE_URL") or "postgresql+psycopg2://orquanta:orquanta-dev-change-me@localhost:5432/orquanta_test",
    )
    parser.add_argument(
        "--redis-url",
        default=os.getenv("REDIS_TEST_URL") or os.getenv("REDIS_URL") or "redis://localhost:6379/0",
    )
    parser.add_argument("--check-only", action="store_true", help="Only probe connectivity without running migrations or task round-trip.")
    parser.add_argument("--skip-celery", action="store_true", help="Skip Celery worker ping and task execution.")
    parser.add_argument("--timeout", type=int, default=15)
    args = parser.parse_args(argv)

    os.environ["REDIS_URL"] = args.redis_url
    pg_status = check_postgres(args.postgres_url)
    redis_status = check_redis(args.redis_url)
    celery_status = {"skipped": True} if args.skip_celery else check_celery(timeout=min(args.timeout, 10))

    report: dict[str, Any] = {
        "postgres": pg_status,
        "redis": redis_status,
        "celery": celery_status,
    }

    prereqs_ok = pg_status.get("ok") and redis_status.get("ok") and (args.skip_celery or celery_status.get("ok"))
    if not prereqs_ok:
        report["status"] = "BLOCKED"
        report["remediation"] = "Start Docker/services: docker compose -f docker-compose.dev.yml up -d postgres redis celery_worker celery_beat"
        print(json.dumps(report, indent=2))
        return 2

    if not args.check_only:
        report["roundtrip"] = run_alembic_and_roundtrip(args.postgres_url, args.skip_celery, args.timeout)
        report["status"] = "LIVE_STAGING_VERIFIED" if report["roundtrip"].get("ok") else "FAILED"
        print(json.dumps(report, indent=2))
        return 0 if report["roundtrip"].get("ok") else 1

    report["status"] = "PREFLIGHT_OK"
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
