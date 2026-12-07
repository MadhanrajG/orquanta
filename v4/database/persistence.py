"""
OrQuanta Agentic v1.0 — Goal and Job Persistence Layer

Durable storage for Goals (MasterOrchestrator) and Jobs (JobPipeline).
Uses the same psycopg2/SQLite pattern as auth.py — no new dependencies.
Survives Render restarts: state is restored on startup from this store.

All writes are fire-and-forget (errors logged, never raised) so a DB
outage can never bring down the in-memory orchestrator.
"""

from __future__ import annotations

import json
import logging
import os

from .dsn import libpq_dsn as _libpq_dsn
from typing import Any

logger = logging.getLogger("orquanta.persistence")

_DATABASE_URL = os.getenv("DATABASE_URL", "")
# Accept all common SQLAlchemy PostgreSQL URL prefixes (sync + async drivers)
_USE_PG = _DATABASE_URL.startswith((
    "postgresql://",
    "postgres://",
    "postgresql+asyncpg://",
    "postgresql+psycopg2://",
    "postgresql+psycopg://",
))

if _USE_PG:
    try:
        import psycopg2
        import psycopg2.extras
    except ImportError as exc:
        # Fail closed: a configured PostgreSQL deployment must never
        # silently fall back to SQLite.
        raise RuntimeError(
            "DATABASE_URL is configured for PostgreSQL but psycopg2-binary "
            "is not installed. Refusing to start to avoid silent SQLite fallback."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db")


def _ph() -> str:
    return "%s" if _USE_PG else "?"


def _get_db():
    if _USE_PG:
        from .pg_pool import get_pooled_connection
        return get_pooled_connection(_DATABASE_URL)
    import sqlite3
    conn = sqlite3.connect(_DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_tables() -> None:
    """Schema is owned by Alembic migrations. No runtime table creation here."""
    logger.info("[Persistence] Schema managed by Alembic migrations; skipping runtime table creation.")


def upsert_goal(goal: dict[str, Any]) -> None:
    """Insert or update a goal record. Never raises — DB errors are logged only."""
    ph = _ph()
    sql = f"""
        INSERT INTO goals
            (id, organization_id, user_id, raw_text, status, plan,
             reasoning_log, completed_tasks, failed_tasks,
             cost_incurred_usd, created_at, updated_at)
        VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
        ON CONFLICT (id) DO UPDATE SET
            organization_id    = excluded.organization_id,
            user_id            = excluded.user_id,
            raw_text           = excluded.raw_text,
            status             = excluded.status,
            plan               = excluded.plan,
            reasoning_log      = excluded.reasoning_log,
            completed_tasks    = excluded.completed_tasks,
            failed_tasks       = excluded.failed_tasks,
            cost_incurred_usd  = excluded.cost_incurred_usd,
            updated_at         = excluded.updated_at
    """
    params = (
        goal.get("goal_id", goal.get("id", "")),
        goal.get("organization_id", ""),
        goal.get("user_id", ""),
        goal.get("raw_text", ""),
        goal.get("status", "decomposing"),
        json.dumps(goal.get("plan", {})),
        json.dumps(goal.get("reasoning_log", goal.get("reasoning_steps", []))),
        json.dumps(goal.get("completed_tasks", [])),
        json.dumps(goal.get("failed_tasks", [])),
        goal.get("cost_incurred_usd", 0.0),
        goal.get("created_at", ""),
        goal.get("updated_at", ""),
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[Persistence] upsert_goal({goal.get('goal_id')}) failed: {exc}")


def upsert_job(job: dict[str, Any]) -> None:
    """Insert or update a job record. Never raises — DB errors are logged only."""
    ph = _ph()
    sql = f"""
        INSERT INTO jobs
            (id, organization_id, user_id, intent, gpu_type, gpu_count, provider, region,
             instance_id, status, script, exit_code, cost_incurred_usd, hourly_rate_usd,
             priority_score, artifacts, metadata, created_at, started_at, completed_at, duration_seconds)
        VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
        ON CONFLICT (id) DO UPDATE SET
            organization_id    = excluded.organization_id,
            user_id            = excluded.user_id,
            intent             = excluded.intent,
            gpu_type           = excluded.gpu_type,
            gpu_count          = excluded.gpu_count,
            provider           = excluded.provider,
            region             = excluded.region,
            instance_id        = excluded.instance_id,
            status             = excluded.status,
            script             = excluded.script,
            exit_code          = excluded.exit_code,
            cost_incurred_usd  = excluded.cost_incurred_usd,
            hourly_rate_usd    = excluded.hourly_rate_usd,
            priority_score     = excluded.priority_score,
            artifacts          = excluded.artifacts,
            metadata           = excluded.metadata,
            started_at         = excluded.started_at,
            completed_at       = excluded.completed_at,
            duration_seconds   = excluded.duration_seconds
    """
    params = (
        job.get("job_id", job.get("id", "")),
        job.get("organization_id", ""),
        job.get("user_id", ""),
        job.get("intent", ""),
        job.get("gpu_type", "H100"),
        job.get("gpu_count", 1),
        job.get("provider", "runpod"),
        job.get("region", ""),
        job.get("instance_id", ""),
        job.get("status", "queued"),
        job.get("script", ""),
        job.get("exit_code"),
        job.get("cost_incurred_usd", job.get("cost_usd", 0.0)),
        job.get("hourly_rate_usd", 0.0),
        job.get("priority_score", 0.5),
        json.dumps(job.get("artifacts", [])),
        json.dumps(job.get("metadata", {})),
        job.get("created_at", ""),
        job.get("started_at"),
        job.get("completed_at"),
        job.get("duration_seconds", 0.0),
    )
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning(f"[Persistence] upsert_job({job.get('job_id')}) failed: {exc}")


def load_all_goals() -> list[dict[str, Any]]:
    """Load all goal records. Returns [] on any error."""
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute("SELECT * FROM goals ORDER BY created_at")
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute("SELECT * FROM goals ORDER BY created_at").fetchall()]
        conn.close()
        for row in rows:
            for col in ("plan", "reasoning_log"):
                try:
                    row[col] = json.loads(row.get(col) or "{}")
                except Exception:
                    row[col] = {}
            for col in ("completed_tasks", "failed_tasks"):
                try:
                    row[col] = json.loads(row.get(col) or "[]")
                except Exception:
                    row[col] = []
        logger.info(f"[Persistence] Loaded {len(rows)} goals from DB.")
        return rows
    except Exception as exc:
        logger.warning(f"[Persistence] load_all_goals failed: {exc}")
        return []


def load_all_jobs() -> list[dict[str, Any]]:
    """Load all job records. Returns [] on any error."""
    try:
        conn = _get_db()
        if _USE_PG:
            cur = conn.cursor()
            cur.execute("SELECT * FROM jobs ORDER BY created_at")
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
        else:
            rows = [dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY created_at").fetchall()]
        conn.close()
        for row in rows:
            try:
                row["metadata"] = json.loads(row.get("metadata") or "{}")
            except Exception:
                row["metadata"] = {}
            try:
                row["artifacts"] = json.loads(row.get("artifacts") or "[]")
            except Exception:
                row["artifacts"] = []
        logger.info(f"[Persistence] Loaded {len(rows)} jobs from DB.")
        return rows
    except Exception as exc:
        logger.warning(f"[Persistence] load_all_jobs failed: {exc}")
        return []


# ---------------------------------------------------------------------------
# Durable Webhooks & Delivery Persistence (Migration 008)
# ---------------------------------------------------------------------------

def _exec_commit(sql: str, params: tuple[Any, ...]) -> None:
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, params)
            conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def _fetch_all(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            rows = [dict(r) for r in cur.fetchall()]
            cur.close()
            return rows
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _fetch_one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, params)
            row = cur.fetchone()
            cur.close()
            return dict(row) if row else None
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _decode_webhook(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    try:
        ev = out.get("events")
        out["events"] = json.loads(ev) if isinstance(ev, str) else list(ev or [])
    except Exception:
        out["events"] = []
    out["disabled"] = bool(out.get("disabled", 0))
    out["delivery_count"] = int(out.get("delivery_count") or 0)
    return out


def create_webhook_record(record: dict[str, Any]) -> dict[str, Any]:
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO webhooks
            (id, user_id, organization_id, url, events, description, secret,
             inbound_token, disabled, created_at, last_delivery, delivery_count)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})""",
        (
            record["id"],
            record["user_id"],
            record.get("organization_id"),
            record["url"],
            json.dumps(record.get("events", [])),
            record.get("description", ""),
            record["secret"],
            record["inbound_token"],
            1 if record.get("disabled") else 0,
            record["created_at"],
            record.get("last_delivery"),
            int(record.get("delivery_count", 0)),
        ),
    )
    return get_webhook_record(record["id"]) or record


def get_webhook_record(webhook_id: str) -> dict[str, Any] | None:
    ph = _ph()
    return _decode_webhook(_fetch_one(f"SELECT * FROM webhooks WHERE id = {ph}", (webhook_id,)))


def get_webhook_by_inbound_token(token: str) -> dict[str, Any] | None:
    ph = _ph()
    return _decode_webhook(_fetch_one(f"SELECT * FROM webhooks WHERE inbound_token = {ph}", (token,)))


def list_webhook_records(user_id: str, organization_id: str | None = None) -> list[dict[str, Any]]:
    ph = _ph()
    if organization_id is not None:
        rows = _fetch_all(
            f"SELECT * FROM webhooks WHERE user_id = {ph} AND (organization_id = {ph} OR organization_id IS NULL) ORDER BY created_at DESC",
            (user_id, organization_id),
        )
    else:
        rows = _fetch_all(
            f"SELECT * FROM webhooks WHERE user_id = {ph} ORDER BY created_at DESC",
            (user_id,),
        )
    return [_decode_webhook(r) for r in rows if r]


def list_active_webhooks_for_event(event_type: str, user_id: str | None = None) -> list[dict[str, Any]]:
    ph = _ph()
    if user_id is not None:
        rows = _fetch_all(
            f"SELECT * FROM webhooks WHERE disabled = 0 AND user_id = {ph}",
            (user_id,),
        )
    else:
        rows = _fetch_all("SELECT * FROM webhooks WHERE disabled = 0")
    out: list[dict[str, Any]] = []
    for r in rows:
        dec = _decode_webhook(r)
        if dec and event_type in dec["events"]:
            out.append(dec)
    return out


def update_webhook_record(webhook_id: str, url: str, events: list[str], description: str) -> dict[str, Any] | None:
    ph = _ph()
    _exec_commit(
        f"UPDATE webhooks SET url = {ph}, events = {ph}, description = {ph} WHERE id = {ph}",
        (url, json.dumps(events), description, webhook_id),
    )
    return get_webhook_record(webhook_id)


def set_webhook_disabled(webhook_id: str, disabled: bool) -> None:
    ph = _ph()
    _exec_commit(
        f"UPDATE webhooks SET disabled = {ph} WHERE id = {ph}",
        (1 if disabled else 0, webhook_id),
    )


def delete_webhook_record(webhook_id: str) -> None:
    ph = _ph()
    _exec_commit(f"DELETE FROM webhook_deliveries WHERE webhook_id = {ph}", (webhook_id,))
    _exec_commit(f"DELETE FROM webhooks WHERE id = {ph}", (webhook_id,))


def record_webhook_delivery(webhook_id: str, delivery: dict[str, Any]) -> None:
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO webhook_deliveries
            (id, webhook_id, event, url, attempted_at, status, http_status, response, delivery_key)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})""",
        (
            delivery["id"],
            webhook_id,
            delivery["event"],
            delivery["url"],
            delivery["attempted_at"],
            delivery["status"],
            delivery.get("http_status"),
            delivery.get("response"),
            delivery.get("delivery_key"),
        ),
    )
    _exec_commit(
        f"UPDATE webhooks SET last_delivery = {ph}, delivery_count = delivery_count + 1 WHERE id = {ph}",
        (delivery["attempted_at"], webhook_id),
    )


def list_webhook_deliveries(webhook_id: str, limit: int = 50) -> list[dict[str, Any]]:
    ph = _ph()
    rows = _fetch_all(
        f"""SELECT id, webhook_id, event, url, attempted_at, status, http_status, response, delivery_key
            FROM webhook_deliveries
            WHERE webhook_id = {ph}
            ORDER BY attempted_at ASC
            LIMIT {ph}""",
        (webhook_id, int(limit)),
    )
    return rows


# ---------------------------------------------------------------------------
# Durable Schedules & Run History Persistence (Migration 008)
# ---------------------------------------------------------------------------

def _decode_schedule(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    try:
        ch = out.get("notify_channels")
        out["notify_channels"] = json.loads(ch) if isinstance(ch, str) else list(ch or [])
    except Exception:
        out["notify_channels"] = ["email", "in_app"]
    out["enabled"] = bool(out.get("enabled", 1))
    out["budget_usd"] = float(out.get("budget_usd") or 0.0)
    out["run_count"] = int(out.get("run_count") or 0)
    return out


def create_schedule_record(record: dict[str, Any]) -> dict[str, Any]:
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO schedules
            (id, user_id, organization_id, goal, cron_expr, budget_usd, gpu_type,
             provider, description, enabled, notify_channels, created_at,
             next_run, last_run, run_count, last_status)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})""",
        (
            record["id"],
            record["user_id"],
            record.get("organization_id"),
            record["goal"],
            record["cron_expr"],
            float(record["budget_usd"]),
            record["gpu_type"],
            record.get("provider"),
            record.get("description", ""),
            1 if record.get("enabled", True) else 0,
            json.dumps(record.get("notify_channels", ["email", "in_app"])),
            record["created_at"],
            record.get("next_run"),
            record.get("last_run"),
            int(record.get("run_count", 0)),
            record.get("last_status"),
        ),
    )
    return get_schedule_record(record["id"]) or record


def get_schedule_record(schedule_id: str) -> dict[str, Any] | None:
    ph = _ph()
    return _decode_schedule(_fetch_one(f"SELECT * FROM schedules WHERE id = {ph}", (schedule_id,)))


def list_schedule_records(user_id: str, organization_id: str | None = None) -> list[dict[str, Any]]:
    ph = _ph()
    if organization_id is not None:
        rows = _fetch_all(
            f"SELECT * FROM schedules WHERE user_id = {ph} AND (organization_id = {ph} OR organization_id IS NULL) ORDER BY created_at DESC",
            (user_id, organization_id),
        )
    else:
        rows = _fetch_all(
            f"SELECT * FROM schedules WHERE user_id = {ph} ORDER BY created_at DESC",
            (user_id,),
        )
    return [_decode_schedule(r) for r in rows if r]


def list_enabled_due_candidates() -> list[dict[str, Any]]:
    rows = _fetch_all("SELECT * FROM schedules WHERE enabled = 1 AND next_run IS NOT NULL")
    return [_decode_schedule(r) for r in rows if r]


def update_schedule_record(schedule_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {
        "goal", "cron_expr", "budget_usd", "gpu_type", "provider",
        "description", "enabled", "notify_channels", "next_run",
        "last_run", "run_count", "last_status",
    }
    assignments: list[str] = []
    params: list[Any] = []
    ph = _ph()
    for k, v in fields.items():
        if k not in allowed:
            continue
        assignments.append(f"{k} = {ph}")
        if k == "enabled":
            params.append(1 if v else 0)
        elif k == "notify_channels":
            params.append(json.dumps(v))
        else:
            params.append(v)
    if assignments:
        params.append(schedule_id)
        _exec_commit(
            f"UPDATE schedules SET {', '.join(assignments)} WHERE id = {ph}",
            tuple(params),
        )
    return get_schedule_record(schedule_id)


def delete_schedule_record(schedule_id: str) -> None:
    ph = _ph()
    _exec_commit(f"DELETE FROM schedule_runs WHERE schedule_id = {ph}", (schedule_id,))
    _exec_commit(f"DELETE FROM schedules WHERE id = {ph}", (schedule_id,))


def record_schedule_run(schedule_id: str, run: dict[str, Any]) -> None:
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO schedule_runs (run_id, schedule_id, job_id, goal_id, fired_at, goal, status)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph})""",
        (
            run["run_id"],
            schedule_id,
            run["job_id"],
            run.get("goal_id"),
            run["fired_at"],
            run["goal"],
            run["status"],
        ),
    )


def update_schedule_run_status(run_id: str, status: str, goal_id: str | None = None) -> None:
    ph = _ph()
    if goal_id is not None:
        _exec_commit(
            f"UPDATE schedule_runs SET status = {ph}, goal_id = {ph} WHERE run_id = {ph}",
            (status, goal_id, run_id),
        )
    else:
        _exec_commit(
            f"UPDATE schedule_runs SET status = {ph} WHERE run_id = {ph}",
            (status, run_id),
        )


def list_schedule_runs(schedule_id: str, limit: int = 50) -> list[dict[str, Any]]:
    ph = _ph()
    return _fetch_all(
        f"""SELECT run_id, schedule_id, job_id, goal_id, fired_at, goal, status
            FROM schedule_runs
            WHERE schedule_id = {ph}
            ORDER BY fired_at ASC
            LIMIT {ph}""",
        (schedule_id, int(limit)),
    )


# ---------------------------------------------------------------------------
# Durable Deployment Wizard Sessions (Migration 009)
# ---------------------------------------------------------------------------

def _decode_wizard_session(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for col in ("compatibility_result", "governance_decision"):
        raw = out.get(col)
        if isinstance(raw, str):
            try:
                out[col] = json.loads(raw)
            except Exception:
                out[col] = None
    out["step"] = int(out.get("step") or 1)
    out["gpu_count"] = int(out.get("gpu_count") or 1)
    if out.get("cost_estimate_usd") is not None:
        out["cost_estimate_usd"] = float(out["cost_estimate_usd"])
    return out


def save_wizard_session(sess: dict[str, Any]) -> None:
    ph = _ph()
    compat_json = json.dumps(sess.get("compatibility_result")) if sess.get("compatibility_result") is not None else None
    gov_json = json.dumps(sess.get("governance_decision")) if sess.get("governance_decision") is not None else None
    _exec_commit(
        f"""INSERT INTO wizard_sessions
            (session_id, user_id, organization_id, step, status, model_id, engine, quantisation,
             gpu_model, gpu_count, provider, region, compatibility_result,
             cost_estimate_usd, governance_decision, deployment_id,
             created_at, expires_at, updated_at)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
            ON CONFLICT (session_id) DO UPDATE SET
                organization_id = CASE WHEN excluded.organization_id != '' THEN excluded.organization_id ELSE wizard_sessions.organization_id END,
                step = excluded.step,
                status = excluded.status,
                model_id = excluded.model_id,
                engine = excluded.engine,
                quantisation = excluded.quantisation,
                gpu_model = excluded.gpu_model,
                gpu_count = excluded.gpu_count,
                provider = excluded.provider,
                region = excluded.region,
                compatibility_result = excluded.compatibility_result,
                cost_estimate_usd = excluded.cost_estimate_usd,
                governance_decision = excluded.governance_decision,
                deployment_id = excluded.deployment_id,
                updated_at = excluded.updated_at""",
        (
            sess["session_id"],
            sess["user_id"],
            sess.get("organization_id", ""),
            int(sess.get("step", 1)),
            sess.get("status", "active"),
            sess.get("model_id"),
            sess.get("engine"),
            sess.get("quantisation"),
            sess.get("gpu_model"),
            int(sess.get("gpu_count", 1)),
            sess.get("provider"),
            sess.get("region"),
            compat_json,
            sess.get("cost_estimate_usd"),
            gov_json,
            sess.get("deployment_id"),
            sess["created_at"],
            sess["expires_at"],
            sess["updated_at"],
        ),
    )


def get_wizard_session_record(session_id: str) -> dict[str, Any] | None:
    ph = _ph()
    return _decode_wizard_session(
        _fetch_one(f"SELECT * FROM wizard_sessions WHERE session_id = {ph}", (session_id,))
    )


# ---------------------------------------------------------------------------
# Durable Billing Subscriptions, Stripe Webhook Events & Free Notebooks (010)
# ---------------------------------------------------------------------------

def _decode_billing_subscription(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["cancel_at_period_end"] = bool(out.get("cancel_at_period_end", 0))
    out["gpu_spend_managed_usd"] = float(out.get("gpu_spend_managed_usd") or 0.0)
    out["last_event_ts"] = int(out.get("last_event_ts") or 0)
    return out


def upsert_billing_subscription(sub: dict[str, Any]) -> None:
    from datetime import datetime, timezone

    now = sub.get("updated_at") or datetime.now(timezone.utc).isoformat()
    created_at = sub.get("created_at") or now
    event_ts = int(sub.get("last_event_ts") or 0)
    sub_id_val = sub.get("stripe_subscription_id") or None
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO billing_subscriptions
            (org_id, stripe_customer_id, stripe_subscription_id, plan, status,
             trial_end, current_period_end, cancel_at_period_end,
             gpu_spend_managed_usd, last_event_ts, created_at, updated_at)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
            ON CONFLICT (org_id) DO UPDATE SET
                stripe_customer_id = excluded.stripe_customer_id,
                stripe_subscription_id = COALESCE(excluded.stripe_subscription_id, billing_subscriptions.stripe_subscription_id),
                plan = excluded.plan,
                status = excluded.status,
                trial_end = COALESCE(excluded.trial_end, billing_subscriptions.trial_end),
                current_period_end = CASE WHEN excluded.current_period_end != '' THEN excluded.current_period_end ELSE billing_subscriptions.current_period_end END,
                cancel_at_period_end = excluded.cancel_at_period_end,
                gpu_spend_managed_usd = excluded.gpu_spend_managed_usd,
                last_event_ts = excluded.last_event_ts,
                updated_at = excluded.updated_at
            WHERE excluded.last_event_ts = 0
               OR excluded.last_event_ts >= billing_subscriptions.last_event_ts""",
        (
            sub["org_id"],
            sub.get("stripe_customer_id", ""),
            sub_id_val,
            sub.get("plan", "free"),
            sub.get("status", "active"),
            sub.get("trial_end"),
            sub.get("current_period_end", ""),
            1 if sub.get("cancel_at_period_end") else 0,
            float(sub.get("gpu_spend_managed_usd") or 0.0),
            event_ts,
            created_at,
            now,
        ),
    )
    # Keep organizations.plan / stripe_* synced when an organization row exists
    try:
        org_plan = "free" if sub.get("status") == "canceled" else (sub.get("plan") or "free")
        _exec_commit(
            f"""UPDATE organizations
                SET plan = {ph}, stripe_customer_id = {ph}, stripe_subscription_id = {ph}, updated_at = {ph}
                WHERE id = {ph}""",
            (
                org_plan,
                sub.get("stripe_customer_id") or None,
                sub_id_val,
                now,
                sub["org_id"],
            ),
        )
    except Exception:
        pass


def get_billing_subscription_record(org_id: str) -> dict[str, Any] | None:
    ph = _ph()
    return _decode_billing_subscription(
        _fetch_one(f"SELECT * FROM billing_subscriptions WHERE org_id = {ph}", (org_id,))
    )


def record_stripe_webhook_event_if_new(event_id: str, event_type: str, org_id: str | None = None) -> bool:
    """Atomically record a Stripe event ID. Returns True if new, False if duplicate."""
    from datetime import datetime, timezone

    if not event_id:
        return True
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                """INSERT INTO stripe_webhook_events (event_id, event_type, org_id, processed_at)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (event_id) DO NOTHING
                   RETURNING event_id""",
                (event_id, event_type, org_id, now),
            )
            inserted = cur.fetchone() is not None
            conn.commit()
            cur.close()
            return inserted
        cur = conn.execute(
            """INSERT OR IGNORE INTO stripe_webhook_events (event_id, event_type, org_id, processed_at)
               VALUES (?, ?, ?, ?)""",
            (event_id, event_type, org_id, now),
        )
        conn.commit()
        return cur.rowcount > 0
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


def save_free_notebook(record: dict[str, Any]) -> None:
    ph = _ph()
    _exec_commit(
        f"""INSERT INTO free_notebooks
            (job_id, user_id, organization_id, goal, task_type, model_id, filename, notebook_json, created_at)
            VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})
            ON CONFLICT (job_id) DO UPDATE SET
                notebook_json = excluded.notebook_json,
                filename = excluded.filename""",
        (
            record["job_id"],
            record.get("user_id", "anon"),
            record.get("organization_id"),
            record.get("goal", ""),
            record.get("task_type"),
            record.get("model_id"),
            record["filename"],
            record["notebook_json"],
            record["created_at"],
        ),
    )


def get_free_notebook_record(job_id: str) -> dict[str, Any] | None:
    ph = _ph()
    return _fetch_one(f"SELECT * FROM free_notebooks WHERE job_id = {ph}", (job_id,))


def list_free_notebook_records(
    user_id: str,
    organization_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    ph = _ph()
    safe_limit = max(1, min(int(limit or 50), 200))
    cols = "job_id, user_id, organization_id, goal, task_type, model_id, filename, created_at"
    if organization_id:
        return _fetch_all(
            f"""SELECT {cols} FROM free_notebooks
                WHERE user_id = {ph} AND organization_id = {ph}
                ORDER BY created_at DESC LIMIT {ph}""",
            (user_id, organization_id, safe_limit),
        )
    return _fetch_all(
        f"""SELECT {cols} FROM free_notebooks
            WHERE user_id = {ph}
            ORDER BY created_at DESC LIMIT {ph}""",
        (user_id, safe_limit),
    )


# ---------------------------------------------------------------------------
# Append-Only, Idempotent Usage & Cost Metering Ledger (Migration 014)
# ---------------------------------------------------------------------------

def record_metering_event(
    *,
    organization_id: str,
    idempotency_key: str,
    resource_type: str,
    quantity: float,
    unit: str,
    provider_cost_usd: float = 0.0,
    customer_cost_usd: float = 0.0,
    user_id: str = "",
    resource_id: str = "",
    provider: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Append an idempotent usage/cost event to metering_ledger.

    Duplicate (organization_id, idempotency_key) inserts are ignored (never
    double-billed) and return the existing ledger entry.
    """
    import uuid
    from datetime import datetime, timezone

    if not organization_id or not idempotency_key:
        raise ValueError("organization_id and idempotency_key are required for metering_ledger")

    entry_id = f"mtr-{uuid.uuid4().hex[:16]}"
    now = datetime.now(timezone.utc).isoformat()
    meta_json = json.dumps(metadata or {})
    ph = _ph()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                """INSERT INTO metering_ledger
                   (id, organization_id, user_id, idempotency_key, resource_type,
                    resource_id, provider, quantity, unit, provider_cost_usd,
                    customer_cost_usd, metadata, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (organization_id, idempotency_key) DO NOTHING
                   RETURNING *""",
                (
                    entry_id, organization_id, user_id, idempotency_key,
                    resource_type, resource_id, provider, float(quantity), unit,
                    float(provider_cost_usd), float(customer_cost_usd), meta_json, now,
                ),
            )
            row = cur.fetchone()
            conn.commit()
            if row is not None:
                out = dict(row)
                out["deduplicated"] = False
                cur.close()
                return out
            cur.execute(
                "SELECT * FROM metering_ledger WHERE organization_id = %s AND idempotency_key = %s",
                (organization_id, idempotency_key),
            )
            existing = cur.fetchone()
            cur.close()
            if existing is not None:
                out = dict(existing)
                out["deduplicated"] = True
                return out
            return None

        cur = conn.execute(
            f"""INSERT OR IGNORE INTO metering_ledger
                (id, organization_id, user_id, idempotency_key, resource_type,
                 resource_id, provider, quantity, unit, provider_cost_usd,
                 customer_cost_usd, metadata, created_at)
                VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})""",
            (
                entry_id, organization_id, user_id, idempotency_key,
                resource_type, resource_id, provider, float(quantity), unit,
                float(provider_cost_usd), float(customer_cost_usd), meta_json, now,
            ),
        )
        inserted = cur.rowcount > 0
        conn.commit()
        existing = conn.execute(
            f"SELECT * FROM metering_ledger WHERE organization_id = {ph} AND idempotency_key = {ph}",
            (organization_id, idempotency_key),
        ).fetchone()
        if existing is not None:
            out = dict(existing)
            out["deduplicated"] = not inserted
            return out
        return None
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.warning(f"[Persistence] record_metering_event failed: {exc}")
        return None
    finally:
        conn.close()


def list_metering_events(
    organization_id: str,
    resource_type: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """List append-only metering events scoped strictly to organization_id."""
    if not organization_id:
        return []
    ph = _ph()
    safe_limit = max(1, min(int(limit or 200), 1000))
    if resource_type:
        return _fetch_all(
            f"""SELECT * FROM metering_ledger
                WHERE organization_id = {ph} AND resource_type = {ph}
                ORDER BY created_at DESC LIMIT {ph}""",
            (organization_id, resource_type, safe_limit),
        )
    return _fetch_all(
        f"""SELECT * FROM metering_ledger
            WHERE organization_id = {ph}
            ORDER BY created_at DESC LIMIT {ph}""",
        (organization_id, safe_limit),
    )


def get_metering_reconciliation(organization_id: str) -> dict[str, Any]:
    """Reconcile provider cost vs billed customer charges per resource_type for an org."""
    if not organization_id:
        return {"organization_id": "", "by_resource_type": {}, "total_provider_cost_usd": 0.0, "total_customer_cost_usd": 0.0, "margin_usd": 0.0, "event_count": 0}
    ph = _ph()
    rows = _fetch_all(
        f"""SELECT resource_type, unit,
                   COUNT(*) AS event_count,
                   COALESCE(SUM(quantity), 0.0) AS total_quantity,
                   COALESCE(SUM(provider_cost_usd), 0.0) AS total_provider_cost_usd,
                   COALESCE(SUM(customer_cost_usd), 0.0) AS total_customer_cost_usd
            FROM metering_ledger
            WHERE organization_id = {ph}
            GROUP BY resource_type, unit""",
        (organization_id,),
    )
    by_type: dict[str, Any] = {}
    tot_prov = 0.0
    tot_cust = 0.0
    tot_events = 0
    for r in rows:
        prov = float(r.get("total_provider_cost_usd") or 0.0)
        cust = float(r.get("total_customer_cost_usd") or 0.0)
        cnt = int(r.get("event_count") or 0)
        tot_prov += prov
        tot_cust += cust
        tot_events += cnt
        by_type[str(r["resource_type"])] = {
            "unit": r["unit"],
            "event_count": cnt,
            "total_quantity": round(float(r.get("total_quantity") or 0.0), 6),
            "provider_cost_usd": round(prov, 6),
            "customer_cost_usd": round(cust, 6),
            "delta_usd": round(cust - prov, 6),
        }
    return {
        "organization_id": organization_id,
        "by_resource_type": by_type,
        "total_provider_cost_usd": round(tot_prov, 6),
        "total_customer_cost_usd": round(tot_cust, 6),
        "margin_usd": round(tot_cust - tot_prov, 6),
        "event_count": tot_events,
    }
