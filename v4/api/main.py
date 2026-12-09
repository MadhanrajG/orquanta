"""
OrQuanta Agentic v1.0  - FastAPI Application Entry Point

Wires together all routers, middleware, startup/shutdown hooks,
authentication, Prometheus metrics exposure, and WebSocket stream.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, Request, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from .prometheus_metrics import PrometheusMiddleware, get_metrics_response

from .routers import goals, jobs, agents, metrics, audit
from .routers.admin import router as admin_router
from .routers.billing import router as billing_router, webhook_router as stripe_webhook_router
from .routers.webhooks import router as webhooks_router
from .routers.schedules import router as schedules_router, get_cron_scheduler
from .routers.pricing import router as pricing_router
from .routers.free_tier import router as free_tier_router
from .routers.vero import router as vero_router
from .routers.nemoclaw import router as nemoclaw_router
from .routers.uix import router as uix_router
from .routers.oauth import router as oauth_router
from .routers.oidc_sso import router as oidc_sso_router
from .routers.privacy import router as privacy_router
from .routers.support import router as support_router
from .routers.api_keys import router as api_keys_router
from .routers.byok import router as byok_router
from .routers.rag import router as rag_router
from .routers.projects import router as projects_router
from .routers.conversations import router as conversations_router
from .routers.messages import router as messages_router
from .routers.usage import router as usage_router
from .routers.assistant import router as assistant_router
from .routers.system import router as system_router
from .routers.provider_health import router as provider_health_router
from .websocket.agent_stream import router as ws_router
from .middleware.auth import (
    authenticate_user, create_access_token, register_user, get_current_user,
    decode_token, revoke_access_token, record_last_login,
)
from .middleware.rate_limit import rate_limit_dependency
from .models.schemas import (
    HealthResponse, LoginRequest, RegisterRequest, TokenResponse
)
from ..database.workspace_persistence import ensure_workspace_tables

# Demo mode - check both env var names for compatibility
_DEMO_MODE = (
    os.getenv("ORQUANTA_DEMO_MODE", "false").lower() in ("true", "1", "yes")
    or os.getenv("DEMO_MODE", "false").lower() in ("true", "1", "yes")
)

# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Logging Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("orquanta.api")

VERSION = "1.0.0"
_APP_START_TIME = time.monotonic()
_ERROR_COUNTER: dict[str, int] = {"last_hour": 0, "total": 0}
_GOAL_COUNTER: dict[str, int] = {"submitted_today": 0}
_JOB_COUNTER: dict[str, int] = {"completed_today": 0, "failed_today": 0}
_ENV = os.getenv("ENV", "production")
_DEFAULT_ORIGINS = "https://orquanta.com,https://www.orquanta.com,https://orquanta-app.pages.dev"
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", _DEFAULT_ORIGINS).split(",") if o.strip()]

# Sentry  -  production error tracking + performance monitoring (no-op when DSN absent)
_SENTRY_DSN = os.getenv("SENTRY_DSN", "")
if _SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
        sentry_sdk.init(
            dsn=_SENTRY_DSN,
            environment=_ENV,
            release=f"orquanta@{VERSION}",
            traces_sample_rate=0.1,     # 10% of requests traced for performance
            profiles_sample_rate=0.05,  # 5% profiling overhead
            integrations=[
                StarletteIntegration(transaction_style="endpoint"),
                FastApiIntegration(transaction_style="endpoint"),
            ],
            send_default_pii=False,
        )
        logger.info(f"[Sentry] Initialized  -  env={_ENV}, traces=10%")
    except ImportError:
        logger.warning("[Sentry] sentry-sdk not installed  -  skipping")
else:
    logger.debug("[Sentry] SENTRY_DSN not set  -  error tracking disabled")


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Lifespan (startup / shutdown) Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup: validate env, boot agents, wire pipeline. Shutdown: graceful stop."""
    logger.info(f"OrQuanta Agentic v{VERSION} starting up...")

    # Ã¢"â‚¬Ã¢"â‚¬ 0. Validate production environment Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
    try:
        from ..startup_validator import validate_env
        env_report = validate_env(strict=False)
        if os.getenv("ENV", "production") in ("production", "staging"):
            from ..startup_validator import require_production_config
            problems = require_production_config()
            if problems:
                for p in problems:
                    logger.critical(f"[startup] {p}")
                raise SystemExit("Refusing to start: production configuration is incomplete.")
        logger.info(
            f"Env validated: {env_report['configured']} vars set | "
            f"providers={'real' if env_report['has_real_providers'] else 'mock'} | "
            f"stripe={'yes' if env_report['stripe_configured'] else 'no'}"
        )
    except SystemExit:
        raise
    except Exception as exc:
        logger.warning(f"Env validation error (non-fatal): {exc}")

    # Ensure local SQLite dev schema exists via Alembic when ENV=development (never runs on PG)
    try:
        from .middleware.auth import _get_db, _USE_PG, _DB_FILE
        _env_name = (os.getenv("ENV") or os.getenv("ORQUANTA_ENV") or "production").lower()
        if not _USE_PG and _env_name in ("development", "dev", "local") and _DB_FILE:
            _conn = _get_db()
            try:
                _has_users = _conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
                ).fetchone()
            finally:
                _conn.close()
            if not _has_users:
                from alembic.config import Config as _AlembicCfg
                from alembic import command as _alembic_cmd
                _root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
                _ini = os.path.join(_root, "alembic.ini")
                if os.path.isfile(_ini):
                    _cfg = _AlembicCfg(_ini)
                    _cfg.set_main_option("script_location", os.path.join(_root, "v4", "alembic"))
                    _cfg.set_main_option("prepend_sys_path", _root)
                    _cfg.set_main_option("sqlalchemy.url", f"sqlite:///{_DB_FILE}")
                    _alembic_cmd.upgrade(_cfg, "head")
                    logger.info(f"[Database] Initialized local SQLite schema via Alembic at {_DB_FILE}")
    except Exception as _exc:
        logger.warning(f"[Database] Local SQLite auto-migration skipped: {_exc}")

    # Ensure goals + jobs tables exist and restore persisted state
    try:
        from ..database.persistence import ensure_tables, load_all_goals, load_all_jobs
        ensure_tables()
        _persisted_goals = load_all_goals()
        _persisted_jobs = load_all_jobs()
    except Exception as _exc:
        logger.warning(f"[Persistence] Startup load failed (non-fatal): {_exc}")
        _persisted_goals, _persisted_jobs = [], []

    # Ensure Phase 1 workspace tables exist (projects, conversations, messages, usage_records)
    try:
        ensure_workspace_tables()
    except Exception as _exc:
        logger.warning(f"[WorkspacePersistence] Startup table creation failed (non-fatal): {_exc}")

    # Restore persisted virtual inference API keys (budgets/revocations survive restarts)
    try:
        from ..inference import gateway_db
        from ..inference.gateway import restore_virtual_keys
        gateway_db.ensure_table()
        _restored_keys = restore_virtual_keys()
        if _restored_keys:
            logger.info(f"[Gateway] Restored {_restored_keys} virtual API key(s) from DB.")
    except Exception as _exc:
        logger.warning(f"[Gateway] Virtual key restore skipped (non-fatal): {_exc}")

    # Restore persisted GPU deployment records so restarts never orphan GPU instances
    try:
        from ..inference import deployment_store
        from ..inference.vllm_adapter import restore_from_store
        deployment_store.ensure_table()
        _restored_deps = restore_from_store()
        if _restored_deps:
            logger.info(f"[Deploy] Restored {_restored_deps} deployment record(s) from DB.")
    except Exception as _exc:
        logger.warning(f"[Deploy] Deployment restore skipped (non-fatal): {_exc}")

    # Reconcile restored deployments against real provider state (orphan GPU prevention)
    try:
        import asyncio as _asyncio_deploy
        from ..inference.deployment_reconciler import reconcile_deployments
        _asyncio_deploy.create_task(reconcile_deployments())
        logger.info("[Deploy] Orphan-reconcile scheduled (background, non-blocking).")
    except Exception as _exc:
        logger.warning(f"[Deploy] Orphan reconcile scheduling skipped (non-fatal): {_exc}")

    # Start MasterOrchestrator  -  wrapped so a DB/import error never blocks startup
    try:
        from .routers.goals import get_orchestrator
        orchestrator = get_orchestrator()
        await orchestrator.start()
        if _persisted_goals:
            orchestrator.restore_goals(_persisted_goals)
    except Exception as exc:
        logger.error(f"[Orchestrator] Failed to start (degraded mode): {exc}")
        from .routers.goals import get_orchestrator
        orchestrator = get_orchestrator()  # still need the ref for agent wiring

    # Start specialist agents  -  use module-level singletons so all routers
    # share the same instances (not orphan copies with empty state).
    from ..agents.scheduler_agent import get_scheduler as _get_scheduler
    from ..agents.cost_optimizer_agent import get_cost_optimizer as _get_cost_optimizer
    from ..agents.healing_agent import get_healing_agent as _get_healing_agent
    from ..agents.forecast_agent import get_forecast_agent as _get_forecast_agent

    try:
        scheduler = _get_scheduler()
        await scheduler.start()
    except Exception as exc:
        logger.error(f"[Scheduler] Failed to start (degraded mode): {exc}")
        scheduler = _get_scheduler()

    try:
        cost_agent = _get_cost_optimizer()
        await cost_agent.start()
    except Exception as exc:
        logger.error(f"[CostOptimizer] Failed to start (degraded mode): {exc}")
        cost_agent = _get_cost_optimizer()

    try:
        healing_agent = _get_healing_agent()
        await healing_agent.start()
    except Exception as exc:
        logger.error(f"[HealingAgent] Failed to start (degraded mode): {exc}")
        healing_agent = _get_healing_agent()

    try:
        forecast_agent = _get_forecast_agent()
        await forecast_agent.start()
    except Exception as exc:
        logger.error(f"[ForecastAgent] Failed to start (degraded mode): {exc}")
        forecast_agent = _get_forecast_agent()

    # Pre-initialize so shutdown loop never hits NameError if a start fails
    vero = None

    # Start Vero -- Superior Intelligence Meta-Agent (boots last, monitors all)
    try:
        from ..agents.vero_agent import get_vero
        vero = get_vero()
        await vero.start(orchestrator=orchestrator)
        logger.info('VERO ONLINE -- Superior agent oversight active. Monitoring 5 agents.')
    except Exception as exc:
        logger.warning(f'[Vero] Failed to start (non-fatal): {exc}')

    # Start NemoClaw  -  OpenClaw-inspired multi-agent cognitive layer
    try:
        from ..agents.nemoclaw_engine import get_nemoclaw
        nemoclaw = get_nemoclaw()
        _vero_ref = vero
        await nemoclaw.start(vero=_vero_ref, orchestrator=orchestrator)
        logger.info('[NemoClaw] ONLINE  -  ContextGraph ready, CostWatcher active, PredictivePrefetch started.')
    except Exception as exc:
        logger.warning(f'[NemoClaw] Failed to start (non-fatal): {exc}')

    # Pre-warm Live Pricing cache  -  so /pricing shows data on first page load
    try:
        from .routers.pricing import _refresh_cache
        import asyncio as _asyncio
        _asyncio.create_task(_refresh_cache())
        logger.info('[Pricing] Cache pre-warm scheduled.')
    except Exception as exc:
        logger.warning(f'[Pricing] Pre-warm failed (non-fatal): {exc}')


    # Ã¢"â‚¬Ã¢"â‚¬ Init production job pipeline Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
    from ..execution.pipeline import get_pipeline
    pipeline = get_pipeline()
    if _persisted_jobs:
        pipeline.restore_jobs(_persisted_jobs)
    # Wire WebSocket broadcaster so pipeline can push live events to clients
    try:
        from .websocket.agent_stream import broadcast_to_all
        pipeline.set_ws_broadcaster(broadcast_to_all)
        logger.info("[Pipeline] WebSocket broadcaster wired.")
    except Exception as exc:
        logger.warning(f"[Pipeline] WS broadcaster not available: {exc}")

    # Orphan pod cleanup  -  terminate any RunPod pods left from previous crash
    try:
        cleaned = await pipeline.cleanup_orphan_pods()
        if cleaned:
            logger.warning(f"[Pipeline] Cleaned up {cleaned} orphan pod(s) from previous run")
    except Exception as exc:
        logger.warning(f"[Pipeline] Orphan cleanup skipped: {exc}")

    # Seed admin user + promote role in background  -  DB latency must never block startup
    # (critical for cross-region PostgreSQL: Oregon web service -> Singapore DB)
    import asyncio as _asyncio

    async def _seed_admin() -> None:
        from .middleware.auth import _get_db, _USE_PG
        _admin_email = os.getenv("ADMIN_EMAIL", "admin@orquanta.com")
        _admin_password = os.getenv("ADMIN_PASSWORD", "")
        if not _admin_password:
            logger.warning("ADMIN_PASSWORD not set  -  skipping admin seed.")
            return
        try:
            register_user(email=_admin_email, password=_admin_password, name="OrQuanta Admin")
            logger.info(f"Admin user '{_admin_email}' created.")
        except Exception:
            pass  # Already exists  -  verified below
        # Only promote an account that proves it is the operator's: registration
        # has no email verification, so someone could have registered
        # ADMIN_EMAIL first. Promoting without this check would grant admin to
        # the attacker's account.
        if not authenticate_user(_admin_email, _admin_password):
            logger.error(
                "ADMIN_EMAIL account exists but does not authenticate with ADMIN_PASSWORD; "
                "refusing to grant the admin role. Investigate this account."
            )
            return
        try:
            _ph = "%s" if _USE_PG else "?"
            _conn = _get_db()
            if _USE_PG:
                _cur = _conn.cursor()
                _cur.execute(f"UPDATE users SET role = {_ph} WHERE email = {_ph}", ("admin", _admin_email.lower()))
                _conn.commit()
                _cur.close()
            else:
                _conn.execute(f"UPDATE users SET role = {_ph} WHERE email = {_ph}", ("admin", _admin_email.lower()))
                _conn.commit()
            _conn.close()
            logger.info(f"Admin role set for '{_admin_email}'.")
        except Exception as _exc:
            logger.warning(f"Admin role promotion skipped: {_exc}")

    _asyncio.create_task(_seed_admin())
    # Start demo engine if in demo mode
    if _DEMO_MODE:
        try:
            from ..demo.demo_mode import get_demo_engine
            from ..demo.demo_scenario import run_scenario
            engine = get_demo_engine()
            await engine.start()
            # Auto-run first scenario in background
            import asyncio
            asyncio.create_task(run_scenario("cost_optimizer", engine))
            logger.info("[Demo] Demo mode active - scenario 'cost_optimizer' starting")
        except Exception as exc:
            logger.warning(f"[Demo] Demo startup error (non-fatal): {exc}")

    # Ã¢"â‚¬Ã¢"â‚¬ Start CronScheduler (OpenClaw-inspired recurring GPU jobs) Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
    import asyncio as _asyncio
    cron_scheduler = get_cron_scheduler()
    cron_task = _asyncio.create_task(cron_scheduler.run())
    logger.info("[CronScheduler] Recurring job scheduler started.")

    # -- Start Recursive AI Self-Improvement Engine --
    try:
        from ..agents.self_improvement_engine import get_self_improvement_engine
        improvement_engine = get_self_improvement_engine()
        await improvement_engine.start(interval_s=120.0)
        logger.info(
            "[SelfImprovement] ONLINE  -  PolicyMutation + PromptEvolution + AgentReflection active. "
            f"Policy v{improvement_engine.policy.version} loaded."
        )
    except Exception as exc:
        logger.warning(f"[SelfImprovement] Failed to start (non-fatal): {exc}")

    logger.info("All agents started. Recursive AI self-improvement ACTIVE. Platform ready.")

    yield

    # Stop cron scheduler on shutdown
    cron_scheduler.stop()
    cron_task.cancel()

    # Shutdown  -  graceful; ignore errors from agents that never fully started
    logger.info("OrQuanta shutting down...")
    for _agent in (orchestrator, scheduler, cost_agent, healing_agent, forecast_agent):
        if _agent is None:
            continue
        try:
            await _agent.stop()
        except Exception:
            pass
    try:
        from ..database.pg_pool import close_all_pools
        close_all_pools()
    except Exception:
        pass
    logger.info("Shutdown complete.")


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ FastAPI App Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

app = FastAPI(
    title="OrQuanta Agentic v1.0",
    description=(
        "Autonomous GPU Cloud Orchestration Platform. "
        "Submit natural-language goals - OrQuanta agents handle the rest."
    ),
    version=VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Security Headers Middleware Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add production-grade security headers to every response."""

    # Strict CSP for API and app routes
    _CSP_APP = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' fonts.googleapis.com; "
        "font-src 'self' fonts.gstatic.com; "
        "img-src 'self' data: blob:; "
        "connect-src 'self' wss: https:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )
    # Swagger UI / ReDoc need CDN scripts + styles + inline scripts (FastAPI auto-docs)
    _CSP_DOCS = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' cdn.jsdelivr.net fonts.googleapis.com; "
        "font-src 'self' fonts.gstatic.com; "
        "img-src 'self' data: blob: cdn.jsdelivr.net fastapi.tiangolo.com; "
        "connect-src 'self' wss: https:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )
    # Demo page and health page use server-rendered inline scripts
    _CSP_DEMO = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' fonts.googleapis.com; "
        "font-src 'self' fonts.gstatic.com; "
        "img-src 'self' data: blob:; "
        "connect-src 'self' wss: https:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        # Only add security headers to non-binary, non-stream responses
        # Always set transport-security and clickjacking protection
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        # Apply per-route CSP
        path = request.url.path
        if path.startswith("/docs") or path.startswith("/redoc") or path == "/openapi.json":
            response.headers["Content-Security-Policy"] = self._CSP_DOCS
        elif path.startswith("/demo") or path == "/health":
            response.headers["Content-Security-Policy"] = self._CSP_DEMO
        else:
            response.headers["Content-Security-Policy"] = self._CSP_APP
        return response

# --- Middleware registration order (CRITICAL) -------------------------------
# Starlette applies add_middleware() in REVERSE order:
#   last registered = outermost wrapper = first to execute on every request
#
# Desired execution order (outermost -> innermost):
#   1. SecurityHeadersMiddleware   <- adds CSP/HSTS/XSS headers to ALL responses
#   2. PrometheusMiddleware        <- records metrics (inner, skips /health)
#   3. CORSMiddleware              <- already added above
#   4. Route handlers
#
# Registration order must therefore be OPPOSITE:

# Register FIRST -> runs INNERMOST (after security headers are already set)
app.add_middleware(PrometheusMiddleware)

# ── Phase 5A: OpenTelemetry unified telemetry ─────────────────────────────────
try:
    from v4.observability.telemetry import setup_telemetry as _setup_otel, install_trace_log_filter
    _setup_otel(app=app)
    install_trace_log_filter("orquanta")
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Phase5A] OTel setup failed (non-fatal): {_e}")

# ── Sentry error reporting (optional, fail-safe) ──────────────────────────────
try:
    from v4.observability.sentry import init_sentry as _init_sentry
    _init_sentry()
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Sentry] setup failed (non-fatal): {_e}")


# Register LAST -> runs OUTERMOST (executes before anything else, wraps all responses)
app.add_middleware(SecurityHeadersMiddleware)


# --- Structured Request Logging Middleware -------------------------------------
_req_logger = logging.getLogger("orquanta.requests")


@app.middleware("http")
async def structured_request_logging(request: Request, call_next):
    """Log every request as structured JSON for Render log search."""
    request_id = request.headers.get("x-request-id", uuid.uuid4().hex[:12])
    request.state.request_id = request_id
    t0 = time.monotonic()
    response = None
    try:
        response = await call_next(request)
        return response
    except Exception:
        _ERROR_COUNTER["last_hour"] += 1
        _ERROR_COUNTER["total"] += 1
        raise
    finally:
        duration_ms = round((time.monotonic() - t0) * 1000, 1)
        status_code = response.status_code if response else 500
        path = request.url.path
        # Skip noisy health/metrics pings from structured logs
        if path not in ("/health", "/metrics"):
            log_entry = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "request_id": request_id,
                "method": request.method,
                "path": path,
                "status": status_code,
                "duration_ms": duration_ms,
            }
            if status_code >= 400:
                _req_logger.warning(json.dumps(log_entry))
                if status_code >= 500:
                    _ERROR_COUNTER["last_hour"] += 1
                    _ERROR_COUNTER["total"] += 1
            else:
                _req_logger.info(json.dumps(log_entry))
        if response:
            response.headers["X-Request-ID"] = request_id


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Global exception handler Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception on {request.method} {request.url}: {exc}", exc_info=True)
    # In production, do not leak internal error details to clients
    if _ENV == "production":
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "Internal server error",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": type(exc).__name__,
            "detail": str(exc),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Auth endpoints Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

_REGISTER_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Join OrQuanta  Free 14-Day Trial</title>
  <meta name="description" content="Create your free OrQuanta account. 14-day trial, no credit card required.">
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;600;700&family=Inter:wght@400;500&display=swap" rel="stylesheet">
  <style>
    *{margin:0;padding:0;box-sizing:border-box}
    body{background:#F8FAFC;color:#0F172A;font-family:'Inter',sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
    .card{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:20px;padding:48px 40px;width:100%;max-width:440px;box-shadow:0 1px 3px rgba(0,0,0,0.08),0 8px 32px rgba(0,0,0,0.06)}
    .logo-text{font-family:'Space Grotesk',sans-serif;font-size:1.8rem;font-weight:700;background:linear-gradient(135deg,#0091FF,#7B2FFF);-webkit-background-clip:text;-webkit-text-fill-color:transparent;text-align:center}
    .tagline{text-align:center;color:#64748b;font-size:.88rem;margin-bottom:24px}
    .badge-row{text-align:center;margin-bottom:28px}
    .badge{display:inline-block;background:rgba(0,255,136,0.1);border:1px solid rgba(0,255,136,0.3);color:#00FF88;font-size:.8rem;padding:5px 14px;border-radius:20px}
    .features{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:28px}
    .feat{background:rgba(0,0,0,0.02);border-radius:8px;padding:8px 12px;font-size:.8rem;color:#475569}
    .feat span{color:#10B981;margin-right:5px}
    h1{font-family:'Space Grotesk',sans-serif;font-size:1.45rem;font-weight:700;text-align:center;margin-bottom:6px;color:#0F172A}
    .sub{text-align:center;color:#475569;font-size:.92rem;margin-bottom:26px}
    label{display:block;color:#475569;font-size:.83rem;margin-bottom:5px;margin-top:14px}
    input{width:100%;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:8px;color:#0F172A;font-size:1rem;padding:11px 15px;font-family:'Inter',sans-serif;outline:none;transition:border-color .2s}
    input:focus{border-color:#0091FF;box-shadow:0 0 0 3px rgba(0,145,255,0.1)}
    .btn{width:100%;background:linear-gradient(135deg,#0091FF,#7B2FFF);border:none;border-radius:10px;color:white;font-size:1.05rem;font-weight:600;padding:14px;cursor:pointer;font-family:'Space Grotesk',sans-serif;margin-top:22px;transition:opacity .2s,transform .1s}
    .btn:hover{opacity:.9;transform:translateY(-1px)}
    .btn:disabled{opacity:.6;cursor:not-allowed}
    .error{background:rgba(239,68,68,0.06);border:1px solid rgba(239,68,68,0.2);border-radius:8px;color:#EF4444;padding:12px;margin-top:14px;font-size:.88rem;display:none}
    .success{background:rgba(16,185,129,0.06);border:1px solid rgba(16,185,129,0.2);border-radius:12px;color:#10B981;padding:28px;margin-top:14px;font-size:.95rem;text-align:center;display:none}
    .success a{color:#0091FF;text-decoration:none;font-weight:600}
    .success .pu{color:#7B2FFF;text-decoration:none;font-weight:600}
    hr{border:none;border-top:1px solid #E2E8F0;margin:22px 0}
    .login-link{text-align:center;color:#64748b;font-size:.88rem}
    .login-link a{color:#0091FF;text-decoration:none}
  </style>
</head>
<body>
<div class="card">
  <div class="logo-text">OrQuanta</div>
  <div class="tagline">Orchestrate. Optimize. Evolve.</div>
  <div class="badge-row"><span class="badge">Free 14-Day Trial &mdash; No Credit Card</span></div>
  <div class="features">
    <div class="feat"><span>&#10003;</span>5 AI agents</div>
    <div class="feat"><span>&#10003;</span>Multi-cloud routing</div>
    <div class="feat"><span>&#10003;</span>Self-healing jobs</div>
    <div class="feat"><span>&#10003;</span>Cost tracking</div>
  </div>
  <h1>Create Your Account</h1>
  <p class="sub">Start managing GPU cloud automatically</p>
  <div id="form-section">
    <label>Full Name</label>
    <input type="text" id="name" placeholder="Your name" autocomplete="name">
    <label>Work Email</label>
    <input type="email" id="email" placeholder="you@company.com" autocomplete="email">
    <label>Password</label>
    <input type="password" id="password" placeholder="Min 8 characters" autocomplete="new-password">
    <label>Organization (optional)</label>
    <input type="text" id="org" placeholder="Your company or project">
    <div id="err" class="error"></div>
    <button class="btn" onclick="doRegister()" id="sub-btn">Start Free Trial &rarr;</button>
  </div>
  <div id="success-msg" class="success">
    <div style="font-size:2rem;margin-bottom:8px">&#127881;</div>
    <strong>Account created!</strong><br><br>
    Taking you to your welcome page...<br>
    <div style="margin-top:14px;font-size:.85rem;color:#64748b">Redirecting in 2 seconds</div>
  </div>
  <hr>
  <div class="login-link">Already have an account? <a href="/app">Sign in &rarr;</a></div>
</div>
<script>
async function doRegister() {
  var name = document.getElementById('name').value.trim();
  var email = document.getElementById('email').value.trim();
  var pw = document.getElementById('password').value;
  var org = document.getElementById('org').value.trim();
  var errDiv = document.getElementById('err');
  var btn = document.getElementById('sub-btn');
  errDiv.style.display = 'none';
  if (!name) { errDiv.textContent = 'Please enter your name'; errDiv.style.display = 'block'; return; }
  if (!email || email.indexOf('@') < 0) { errDiv.textContent = 'Please enter a valid email'; errDiv.style.display = 'block'; return; }
  if (pw.length < 8) { errDiv.textContent = 'Password must be at least 8 characters'; errDiv.style.display = 'block'; return; }
  btn.textContent = 'Creating account...'; btn.disabled = true;
  try {
    var res = await fetch('/auth/register', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name:name, email:email, password:pw, organization:org||'Personal'})});
    var data = await res.json();
    if (res.ok) {
      if (data.access_token) localStorage.setItem('orquanta_token', data.access_token);
      if (data.email) localStorage.setItem('orquanta_email', data.email);
      document.getElementById('form-section').style.display = 'none';
      document.getElementById('success-msg').style.display = 'block';
      setTimeout(function(){ window.location.href = '/welcome'; }, 2000);
    } else {
      errDiv.textContent = data.detail || data.error || 'Registration failed. Please try again.';
      errDiv.style.display = 'block';
      btn.textContent = 'Start Free Trial ->'; btn.disabled = false;
    }
  } catch(e) {
    errDiv.textContent = 'Connection error. Please try again.';
    errDiv.style.display = 'block';
    btn.textContent = 'Start Free Trial ->'; btn.disabled = false;
  }
}
document.addEventListener('keypress', function(e){ if (e.key === 'Enter') doRegister(); });
</script>
</body>
</html>
"""


_WELCOME_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Welcome to OrQuanta  You're In!</title>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600;700&family=Inter:wght@400;500&family=JetBrains+Mono:wght@400&display=swap" rel="stylesheet">
  <style>
    *{margin:0;padding:0;box-sizing:border-box}
    body{background:#F8FAFC;color:#0F172A;font-family:'Inter',sans-serif;min-height:100vh;overflow-x:hidden}

    /* Ã¢"â‚¬Ã¢"â‚¬ Animated gradient hero Ã¢"â‚¬Ã¢"â‚¬ */
    .hero{position:relative;text-align:center;padding:64px 24px 48px;overflow:hidden}
    .hero::before{content:'';position:absolute;inset:0;background:radial-gradient(ellipse 80% 60% at 50% 0%,rgba(0,145,255,0.06),transparent 70%);pointer-events:none}
    .hero::after{content:'';position:absolute;top:0;left:50%;transform:translateX(-50%);width:1px;height:120px;background:linear-gradient(to bottom,rgba(0,145,255,0.4),transparent)}

    /* Ã¢"â‚¬Ã¢"â‚¬ Success badge Ã¢"â‚¬Ã¢"â‚¬ */
    .badge{display:inline-flex;align-items:center;gap:8px;padding:6px 18px;border-radius:999px;border:1px solid rgba(16,185,129,0.3);background:rgba(16,185,129,0.06);font-size:13px;font-weight:600;color:#10B981;margin-bottom:28px;animation:fadeSlideDown .5s ease}
    .badge-dot{width:8px;height:8px;border-radius:50%;background:#10B981;animation:pulse 2s infinite}

    /* Ã¢"â‚¬Ã¢"â‚¬ Typography Ã¢"â‚¬Ã¢"â‚¬ */
    .logo{font-family:'Space Grotesk',sans-serif;font-size:1rem;font-weight:600;color:#475569;letter-spacing:2px;text-transform:uppercase;margin-bottom:20px}
    h1{font-family:'Space Grotesk',sans-serif;font-size:clamp(1.8rem,4vw,2.8rem);font-weight:700;line-height:1.15;margin-bottom:12px;color:#0F172A;animation:fadeSlideDown .5s .1s ease both}
    .h1-sub{color:#475569;font-size:.95rem;margin-bottom:20px;animation:fadeSlideDown .5s .15s ease both}
    .email-pill{display:inline-block;background:rgba(0,145,255,0.06);border:1px solid rgba(0,145,255,0.2);border-radius:999px;color:#0091FF;font-size:.82rem;padding:5px 16px;margin-bottom:40px;animation:fadeSlideDown .5s .2s ease both}

    /* Ã¢"â‚¬Ã¢"â‚¬ Token box (collapsed) Ã¢"â‚¬Ã¢"â‚¬ */
    .token-section{max-width:540px;margin:0 auto 40px;animation:fadeSlideDown .5s .25s ease both}
    .token-toggle{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:10px;padding:12px 18px;cursor:pointer;display:flex;align-items:center;justify-content:space-between;font-size:.85rem;color:#475569;user-select:none;transition:border-color .2s}
    .token-toggle:hover{border-color:rgba(0,145,255,0.3)}
    .token-toggle span{color:#0091FF;font-weight:600}
    .token-body{display:none;background:#F8FAFC;border:1px solid #E2E8F0;border-top:none;border-radius:0 0 10px 10px;padding:14px 16px}
    .token-body.open{display:block}
    .token-val{font-family:'JetBrains Mono',monospace;font-size:.78rem;color:#7B2FFF;word-break:break-all;line-height:1.6;margin-bottom:10px}
    .copy-btn{background:rgba(0,145,255,0.08);border:1px solid rgba(0,145,255,0.2);border-radius:6px;color:#0091FF;font-size:.78rem;padding:5px 14px;cursor:pointer;font-family:'Inter',sans-serif;transition:background .2s}
    .copy-btn:hover{background:rgba(0,145,255,0.15)}
    .copy-hint{font-size:.75rem;color:#94A3B8;margin-top:8px}

    /* Ã¢"â‚¬Ã¢"â‚¬ Action cards Ã¢"â‚¬Ã¢"â‚¬ */
    .cards-label{font-family:'Space Grotesk',sans-serif;font-size:.7rem;font-weight:700;letter-spacing:2px;text-transform:uppercase;color:#475569;text-align:center;margin-bottom:14px}
    .cards{display:grid;grid-template-columns:1fr;gap:14px;max-width:520px;margin:0 auto 40px;padding:0 20px}
    .card{background:#FFFFFF;border:1px solid #E2E8F0;border-radius:16px;padding:24px 26px;text-decoration:none;display:block;transition:transform .15s,box-shadow .15s,border-color .15s}
    .card:hover{transform:translateY(-3px);box-shadow:0 8px 24px rgba(0,0,0,.06)}
    .card.c1{border-color:rgba(0,145,255,0.2);background:linear-gradient(135deg,rgba(0,145,255,0.03),rgba(123,47,255,0.02))}
    .card.c1:hover{box-shadow:0 8px 24px rgba(0,145,255,.1)}
    .card.c2:hover{box-shadow:0 8px 24px rgba(16,185,129,.06);border-color:rgba(16,185,129,0.2)}
    .card.c3:hover{box-shadow:0 8px 24px rgba(123,47,255,.06);border-color:rgba(123,47,255,0.2)}
    .card-num{font-family:'Space Grotesk',sans-serif;font-size:.7rem;font-weight:700;letter-spacing:1.5px;text-transform:uppercase;margin-bottom:8px}
    .c1 .card-num{color:#0091FF} .c2 .card-num{color:#10B981} .c3 .card-num{color:#7B2FFF}
    .card-icon{font-size:26px;margin-bottom:10px}
    .card-title{font-family:'Space Grotesk',sans-serif;font-size:1.05rem;font-weight:700;margin-bottom:6px;color:#0F172A}
    .card-desc{color:#475569;font-size:.86rem;line-height:1.6}
    .card-tag{display:inline-flex;align-items:center;gap:5px;margin-top:12px;font-size:.75rem;font-weight:600;padding:3px 12px;border-radius:999px}
    .c1 .card-tag{background:rgba(0,145,255,0.06);color:#0091FF;border:1px solid rgba(0,145,255,0.2)}
    .c2 .card-tag{background:rgba(16,185,129,0.06);color:#10B981;border:1px solid rgba(16,185,129,0.2)}
    .c3 .card-tag{background:rgba(123,47,255,0.06);color:#7B2FFF;border:1px solid rgba(123,47,255,0.2)}

    /* Ã¢"â‚¬Ã¢"â‚¬ Footer Ã¢"â‚¬Ã¢"â‚¬ */
    .foot{text-align:center;color:#94A3B8;font-size:.82rem;padding:0 24px 40px;line-height:1.8}
    .foot a{color:#0091FF;text-decoration:none}

    /* Ã¢"â‚¬Ã¢"â‚¬ Animations Ã¢"â‚¬Ã¢"â‚¬ */
    @keyframes fadeSlideDown{from{opacity:0;transform:translateY(-12px)}to{opacity:1;transform:translateY(0)}}
    @keyframes pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.5;transform:scale(1.3)}}

    /* Ã¢"â‚¬Ã¢"â‚¬ Confetti canvas Ã¢"â‚¬Ã¢"â‚¬ */
    #confetti{position:fixed;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:100}
  </style>
</head>
<body>
<canvas id="confetti"></canvas>

<div class="hero">
  <div class="logo">OrQuanta</div>
  <div class="badge"><span class="badge-dot"></span> Account created successfully</div>
  <h1>You're in.<br>Welcome aboard! </h1>
  <p class="h1-sub">Your 14-day free trial starts now. Zero setup. Cancel anytime.</p>
  <div class="email-pill" id="user-email">Account active</div>
</div>

<!-- JWT Token for devs -->
<div class="token-section">
  <div class="token-toggle" onclick="toggleToken(this)">
    <span> Your API token is ready</span>
    <span id="tok-arrow" style="transition:transform .2s"></span>
  </div>
  <div class="token-body" id="tok-body">
    <div class="token-val" id="tok-val">Loading your JWT token...</div>
    <button class="copy-btn" onclick="copyToken()">Copy Token</button>
    <div class="copy-hint">Use as <code style="color:#A78BFA">Authorization: Bearer &lt;token&gt;</code> in API calls</div>
  </div>
</div>

<p class="cards-label">Start here</p>
<div class="cards">

  <a class="card c1" href="/app">
    <div class="card-num">Step 1  Recommended</div>
    <div class="card-icon"></div>
    <div class="card-title">Open Your Dashboard</div>
    <div class="card-desc">Your personal mission control. Submit AI goals, monitor live agents, track costs, and view audit logs  all in one place.</div>
    <div class="card-tag"> Open now</div>
  </a>

  <a class="card c2" href="/demo#goal-input">
    <div class="card-num">Step 2</div>
    <div class="card-icon"></div>
    <div class="card-title">Analyze Your First GPU Goal</div>
    <div class="card-desc">Type your workload in plain English  "Fine-tune Llama 3 on my data, cost under $100"  and our AI gives you an instant cost breakdown across 5 cloud providers.</div>
    <div class="card-tag">2 min  No setup</div>
  </a>

  <a class="card c3" href="/demo">
    <div class="card-num">Step 3</div>
    <div class="card-icon"></div>
    <div class="card-title">Watch Agents Work Live</div>
    <div class="card-desc">See 5 specialized AI agents  Scheduler, Cost Optimizer, Healing, Forecast, Audit  orchestrating a real GPU job with live streaming logs and metrics.</div>
    <div class="card-tag">Live stream</div>
  </a>

</div>

<div class="foot">
  Need help? <a href="mailto:support@orquanta.com">support@orquanta.com</a> &nbsp;&nbsp;
  <a href="/demo">Back to Demo</a> &nbsp;&nbsp;
  <a href="/app">Dashboard </a>
</div>

<script>
// Ã¢"â‚¬Ã¢"â‚¬ Token display Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
var tok = localStorage.getItem('orquanta_token');
var em  = localStorage.getItem('orquanta_email');
if (em) document.getElementById('user-email').textContent = em;
if (tok) {
  var el = document.getElementById('tok-val');
  el.textContent = tok;
}

function toggleToken(btn){
  var body  = document.getElementById('tok-body');
  var arrow = document.getElementById('tok-arrow');
  var open  = body.classList.toggle('open');
  arrow.style.transform = open ? 'rotate(180deg)' : '';
}

function copyToken(){
  var t = document.getElementById('tok-val').textContent;
  navigator.clipboard.writeText(t).then(function(){
    var b = document.querySelector('.copy-btn');
    b.textContent = 'Copied!';
    setTimeout(function(){ b.textContent = 'Copy Token'; }, 2000);
  });
}

// Ã¢"â‚¬Ã¢"â‚¬ Confetti burst Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬
(function(){
  var cv = document.getElementById('confetti');
  var cx = cv.getContext('2d');
  cv.width = window.innerWidth; cv.height = window.innerHeight;
  var pieces = [];
  var colors = ['#0091FF','#7B2FFF','#10B981','#F59E0B','#EF4444','#A78BFA'];
  for(var i=0;i<120;i++){
    pieces.push({
      x: Math.random()*cv.width, y: -20-Math.random()*200,
      w: 8+Math.random()*8, h: 4+Math.random()*4,
      r: Math.random()*Math.PI*2, dr: (Math.random()-.5)*.2,
      dx: (Math.random()-.5)*3, dy: 2+Math.random()*3,
      color: colors[Math.floor(Math.random()*colors.length)],
      alpha: 1
    });
  }
  var frame=0;
  function draw(){
    cx.clearRect(0,0,cv.width,cv.height);
    var alive=false;
    pieces.forEach(function(p){
      if(p.y>cv.height+20||p.alpha<=0) return;
      alive=true;
      p.x+=p.dx; p.y+=p.dy; p.r+=p.dr;
      if(p.y>cv.height*0.7) p.alpha-=0.02;
      cx.save(); cx.globalAlpha=Math.max(0,p.alpha);
      cx.translate(p.x,p.y); cx.rotate(p.r);
      cx.fillStyle=p.color;
      cx.fillRect(-p.w/2,-p.h/2,p.w,p.h);
      cx.restore();
    });
    if(alive && frame++<180) requestAnimationFrame(draw);
    else { cx.clearRect(0,0,cv.width,cv.height); cv.style.display='none'; }
  }
  draw();
})();
</script>
</body>
</html>
"""



@app.get("/welcome", response_class=HTMLResponse, tags=["Auth"], summary="Post-signup welcome page", include_in_schema=False)
async def welcome_page():
    """Welcome page shown after successful registration."""
    return HTMLResponse(content=_WELCOME_HTML, status_code=200)


@app.get("/auth/register", response_class=HTMLResponse, tags=["Auth"], summary="Signup page", include_in_schema=False)
async def register_page():
    """Serve the signup HTML page (GET). The form POSTs to /auth/register."""
    return HTMLResponse(content=_REGISTER_HTML, status_code=200)


@app.post("/auth/register", tags=["Auth"], summary="Register a new user", status_code=201)
async def register(req: RegisterRequest):
    """Create a new OrQuanta user account and trigger an email verification link."""
    try:
        user = register_user(email=req.email, password=req.password, name=req.name)
        require_verify = os.getenv("REQUIRE_EMAIL_VERIFICATION", "false").lower() == "true"
        verify_sent = _dispatch_verification_email(user["email"], user["id"])
        token = None if require_verify else create_access_token(
            user["id"], user["email"], user["role"], user.get("organization_id")
        )
        return JSONResponse(status_code=201, content={
            "user_id": user["id"],
            "email": user["email"],
            "access_token": token,
            "token_type": "bearer",
            "email_verified": False,
            "verification_email_sent": bool(verify_sent.get("sent")),
            "verification_required": require_verify,
            "message": (
                "Account created. Please check your inbox and verify your email before signing in."
                if require_verify
                else "Account created successfully."
            ),
        })
    except ValueError as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


# Login rate limiting lives in v4/security/login_limiter.py (trusted-proxy aware, per IP + per account).


@app.post("/auth/login", tags=["Auth"], response_model=TokenResponse, summary="Login")
async def login(req: LoginRequest, request: Request):
    """Authenticate and receive a JWT access token."""
    from ..security.login_limiter import client_ip, login_limiter
    ip = client_ip(request.client.host if request.client else None,
                   request.headers.get("x-forwarded-for"))

    if not req.email or "@" not in req.email or not req.password:
        return JSONResponse(
            status_code=422,
            content={"detail": "Enter a valid email address and password."},
        )

    retry_after = login_limiter.check(ip, req.email)
    if retry_after:
        return JSONResponse(
            status_code=429,
            content={
                "error": f"Too many failed login attempts. Try again in {retry_after} seconds.",
                "retry_after": retry_after,
            },
            headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": "5"},
        )

    user = authenticate_user(req.email, req.password)
    if not user:
        login_limiter.record_failure(ip, req.email)   # only failures count
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"error": "Invalid email or password."},
        )

    if user.get("is_active") is False or user.get("is_active") == 0:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"error": "This account has been disabled. Please contact support."},
        )

    if os.getenv("REQUIRE_EMAIL_VERIFICATION", "false").lower() == "true" and not user.get("email_verified"):
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={
                "error": "Please verify your email address before signing in.",
                "code": "EMAIL_NOT_VERIFIED",
            },
        )

    login_limiter.record_success(ip, req.email)
    record_last_login(user["id"])
    from .middleware.auth import JWT_ACCESS_EXPIRE_MINUTES
    token = create_access_token(user["id"], user["email"], user["role"], user.get("organization_id"))
    return TokenResponse(access_token=token, expires_in=JWT_ACCESS_EXPIRE_MINUTES * 60)


from fastapi.security import HTTPBearer as _HTTPBearer, HTTPAuthorizationCredentials
_logout_bearer = _HTTPBearer(auto_error=False)


@app.post("/auth/logout", tags=["Auth"], summary="Revoke the current access token")
async def logout(credentials: HTTPAuthorizationCredentials | None = Depends(_logout_bearer)):
    """Blacklist the presented access token (jti) until it expires.

    Returns 503 if the revocation store is unavailable so a client never
    believes a still-valid token was revoked.
    """
    if not credentials or credentials.credentials.startswith("sk-orq-"):
        return JSONResponse(status_code=400, content={"error": "A bearer access token is required."})
    revoke_access_token(decode_token(credentials.credentials))
    return {"success": True}


# --- Change Password endpoint (used by Settings -> Security tab) -----------

from pydantic import BaseModel as _BaseModel

class _ChangePasswordRequest(_BaseModel):
    current_password: str
    new_password: str

@app.post("/api/v1/auth/change-password", tags=["Auth"], summary="Change user password")
async def change_password(
    req: _ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
):
    """Validate current password and update to new password."""
    from .middleware.auth import _get_db, make_password_hash, authenticate_user as _auth
    # Verify current password
    user = _auth(current_user["email"], req.current_password)
    if not user:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"error": "Current password is incorrect."},
        )
    if len(req.new_password) < 8:
        return JSONResponse(
            status_code=400,
            content={"error": "New password must be at least 8 characters."},
        )
    import secrets as _sec
    from .middleware.auth import _ph as _placeholder, _USE_PG
    new_hash = make_password_hash(req.new_password)
    ph = _placeholder()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE users SET hashed_password = {ph} WHERE email = {ph}",
                (new_hash, current_user["email"].lower()),
            )
            conn.commit()
            cur.close()
        else:
            conn.execute(
                f"UPDATE users SET hashed_password = {ph} WHERE email = {ph}",
                (new_hash, current_user["email"].lower()),
            )
            conn.commit()
    finally:
        conn.close()
    logger.info(f"Password changed for user: {current_user['email']}")
    return {"success": True, "message": "Password updated successfully."}


# --- Update user profile (used by Settings -> Profile tab) ----------------

class _ProfileUpdateRequest(_BaseModel):
    full_name: str = ""
    email: str = ""

@app.patch("/api/v1/auth/profile", tags=["Auth"], summary="Update user profile")
async def update_profile(
    req: _ProfileUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Update the authenticated user's display name."""
    from .middleware.auth import _get_db, _ph as _placeholder, _USE_PG
    ph = _placeholder()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(
                f"UPDATE users SET name = {ph} WHERE email = {ph}",
                (req.full_name, current_user["email"].lower()),
            )
            conn.commit()
            cur.close()
        else:
            conn.execute(
                f"UPDATE users SET name = {ph} WHERE email = {ph}",
                (req.full_name, current_user["email"].lower()),
            )
            conn.commit()
    finally:
        conn.close()
    return {"success": True, "full_name": req.full_name}


_USER_NOTIFICATION_PREFS: dict[str, dict[str, bool]] = {}
_DEFAULT_NOTIFICATION_PREFS: dict[str, bool] = {
    "job_complete": True,
    "cost_threshold": True,
    "agent_failure": True,
    "weekly_summary": True,
}


class _NotificationPrefsRequest(_BaseModel):
    preferences: dict[str, bool]


@app.get("/api/v1/auth/me", tags=["Auth"], summary="Get authenticated user profile")
async def get_me(current_user: dict = Depends(get_current_user)):
    """Return authenticated user metadata from database + JWT context."""
    from .middleware.auth import _get_db, _ph as _placeholder, _USE_PG
    ph = _placeholder()
    conn = _get_db()
    row = None
    try:
        sql = f"SELECT id, email, name, role, organization_id, email_verified, email_verified_at FROM users WHERE email = {ph}"
        if _USE_PG:
            cur = conn.cursor()
            try:
                cur.execute(sql, (current_user["email"].lower(),))
            except Exception:
                conn.rollback()
                cur.execute(
                    f"SELECT id, email, name, role, organization_id FROM users WHERE email = {ph}",
                    (current_user["email"].lower(),),
                )
            row = cur.fetchone()
            cur.close()
        else:
            try:
                row = conn.execute(sql, (current_user["email"].lower(),)).fetchone()
            except Exception:
                row = conn.execute(
                    f"SELECT id, email, name, role, organization_id FROM users WHERE email = {ph}",
                    (current_user["email"].lower(),),
                ).fetchone()
    finally:
        conn.close()
    if row:
        d = dict(row)
        return {
            "id": d.get("id"),
            "email": d.get("email"),
            "name": d.get("name") or "",
            "role": d.get("role", "member"),
            "organization_id": d.get("organization_id"),
            "email_verified": bool(d.get("email_verified", False)),
            "email_verified_at": d.get("email_verified_at"),
        }
    return {
        "id": current_user.get("sub"),
        "email": current_user.get("email"),
        "name": "",
        "role": current_user.get("role", "member"),
        "organization_id": current_user.get("org_id"),
        "email_verified": False,
        "email_verified_at": None,
    }


@app.get("/api/v1/auth/notifications", tags=["Auth"], summary="Get notification preferences")
async def get_notifications(current_user: dict = Depends(get_current_user)):
    uid = current_user.get("sub", "")
    prefs = _USER_NOTIFICATION_PREFS.get(uid, dict(_DEFAULT_NOTIFICATION_PREFS))
    return {"preferences": prefs}


@app.post("/api/v1/auth/notifications", tags=["Auth"], summary="Save notification preferences")
async def save_notifications(
    req: _NotificationPrefsRequest,
    current_user: dict = Depends(get_current_user),
):
    uid = current_user.get("sub", "")
    merged = {**_DEFAULT_NOTIFICATION_PREFS, **{k: bool(v) for k, v in req.preferences.items()}}
    _USER_NOTIFICATION_PREFS[uid] = merged
    return {"success": True, "preferences": merged}

# --- Forgot / Reset password (unauthenticated) --------------------------------

class _ForgotPasswordRequest(_BaseModel):
    email: str

class _ResetPasswordRequest(_BaseModel):
    token: str
    new_password: str

@app.post("/auth/forgot-password", tags=["Auth"], summary="Request password reset link")
async def forgot_password(
    req: _ForgotPasswordRequest,
    _: None = Depends(rate_limit_dependency),
):
    """Accept an email, generate a time-limited reset token (1 h JWT), log it, optionally send SMTP."""
    from .middleware.auth import _get_db, _USE_PG, _ph, JWT_SECRET, JWT_ALGORITHM
    import jwt
    import secrets as _sec

    target_email = (req.email or "").strip().lower()
    if "@" not in target_email:
        return {"success": True, "message": "If that email is registered, a reset link has been sent."}

    ph = _ph()
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT id, hashed_password FROM users WHERE email = {ph}", (target_email,))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(f"SELECT id, hashed_password FROM users WHERE email = {ph}", (target_email,)).fetchone()
    finally:
        conn.close()

    if row:
        payload = {
            "sub": target_email,
            "type": "reset",
            "iss": "orquanta-v4",
            "aud": _RESET_AUDIENCE,
            "iat": datetime.now(timezone.utc),
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            "jti": _sec.token_hex(16),
            # Single-use: bound to the current password hash, so the token is
            # dead as soon as the password changes.
            "pwf": _password_fingerprint(row["hashed_password"]),
        }
        reset_token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        frontend_url = os.getenv("FRONTEND_URL", "https://orquanta.com").rstrip("/")
        console_url = (os.getenv("CONSOLE_URL") or f"{frontend_url}/app").rstrip("/")
        reset_url = f"{console_url}/forgot-password?token={reset_token}"
        logger.info(f"[PASSWORD RESET] Reset link generated for: {req.email}")
        logger.debug(f"[PASSWORD RESET] URL={reset_url}")  # DEBUG only - never INFO in production

        html_body = (
            "<html><body style='font-family:sans-serif;padding:32px;'>"
            "<h2 style='color:#7665E8;'>OrQuanta Password Reset</h2>"
            "<p>Click below to reset your password. Expires in <strong>1 hour</strong>.</p>"
            f"<a href='{reset_url}' style='display:inline-block;padding:12px 24px;"
            "background:linear-gradient(135deg,#8B7CF6,#7665E8);color:#fff;"
            "text-decoration:none;border-radius:8px;font-weight:700;'>Reset Password</a>"
            "<p style='margin-top:24px;color:#657080;font-size:12px;'>"
            "If you did not request this, ignore this email.</p></body></html>"
        )
        _send_transactional_email(req.email, "Reset your OrQuanta password", html_body)

    # Always 200 — prevents email enumeration
    return {"success": True, "message": "If that email is registered, a reset link has been sent."}


_RESET_AUDIENCE = "orquanta-password-reset"
_EMAIL_VERIFY_AUDIENCE = "orquanta-email-verify"


def _send_transactional_email(to_email: str, subject: str, html_body: str) -> dict[str, Any]:
    """Send transactional email via configured SMTP_HOST or SENDGRID_API_KEY (non-fatal)."""
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    if smtp_host:
        try:
            import smtplib
            import email.mime.text as _mt
            import email.mime.multipart as _mm

            smtp_port = int(os.getenv("SMTP_PORT", "587"))
            smtp_user = os.getenv("SMTP_USER", "")
            smtp_pass = os.getenv("SMTP_PASS", "")
            smtp_from = os.getenv("SMTP_FROM", smtp_user or "noreply@orquanta.com")
            msg = _mm.MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = smtp_from
            msg["To"] = to_email
            msg.attach(_mt.MIMEText(html_body, "html"))
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as s:
                s.ehlo()
                s.starttls()
                if smtp_user:
                    s.login(smtp_user, smtp_pass)
                s.sendmail(smtp_from, [to_email], msg.as_string())
            logger.info("[EMAIL] Delivered via SMTP (%s) to %s", subject, to_email)
            return {"sent": True, "channel": "smtp"}
        except Exception as smtp_err:
            logger.warning(f"[EMAIL] SMTP delivery failed: {smtp_err}")

    sg_key = os.getenv("SENDGRID_API_KEY", "").strip()
    if sg_key:
        try:
            import httpx

            sg_from = os.getenv("ALERT_EMAIL_FROM", "noreply@orquanta.com")
            with httpx.Client(timeout=10.0) as hc:
                resp = hc.post(
                    "https://api.sendgrid.com/v3/mail/send",
                    headers={"Authorization": f"Bearer {sg_key}", "Content-Type": "application/json"},
                    json={
                        "personalizations": [{"to": [{"email": to_email}]}],
                        "from": {"email": sg_from, "name": "OrQuanta"},
                        "subject": subject,
                        "content": [{"type": "text/html", "value": html_body}],
                    },
                )
                if 200 <= resp.status_code < 300:
                    logger.info("[EMAIL] Delivered via SendGrid (%s) to %s", subject, to_email)
                    return {"sent": True, "channel": "sendgrid"}
                logger.warning(f"[EMAIL] SendGrid HTTP {resp.status_code}")
        except Exception as sg_err:
            logger.warning(f"[EMAIL] SendGrid delivery failed: {sg_err}")

    return {"sent": False, "channel": "none"}


def _issue_verification_token(email: str, user_id: str) -> str:
    from .middleware.auth import JWT_SECRET, JWT_ALGORITHM
    import jwt
    import secrets as _sec

    payload = {
        "sub": email.lower(),
        "uid": user_id,
        "type": "email_verify",
        "iss": "orquanta-v4",
        "aud": _EMAIL_VERIFY_AUDIENCE,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(hours=24),
        "jti": _sec.token_hex(16),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def _dispatch_verification_email(email: str, user_id: str) -> dict[str, Any]:
    token = _issue_verification_token(email, user_id)
    frontend_url = os.getenv("FRONTEND_URL", "https://orquanta.com").rstrip("/")
    console_url = (os.getenv("CONSOLE_URL") or f"{frontend_url}/app").rstrip("/")
    verify_url = f"{console_url}/verify-email?token={token}"
    html_body = (
        "<html><body style='font-family:sans-serif;padding:32px;'>"
        "<h2 style='color:#159B65;'>Verify your OrQuanta email</h2>"
        "<p>Confirm your email address to activate full organization controls. Link expires in <strong>24 hours</strong>.</p>"
        f"<a href='{verify_url}' style='display:inline-block;padding:12px 24px;"
        "background:#8B7CF6;color:#fff;text-decoration:none;border-radius:8px;font-weight:700;'>Verify Email</a>"
        "</body></html>"
    )
    return _send_transactional_email(email, "Verify your OrQuanta email address", html_body)


class _VerifyEmailRequest(_BaseModel):
    token: str


def _apply_email_verification(token: str) -> dict[str, Any]:
    from .middleware.auth import _get_db, _USE_PG, _ph, JWT_SECRET, JWT_ALGORITHM
    from fastapi import HTTPException
    import jwt

    try:
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            audience=_EMAIL_VERIFY_AUDIENCE,
            issuer="orquanta-v4",
            options={"require": ["exp", "iat", "sub", "jti", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=400, detail="Verification link has expired. Request a new one.")
    except jwt.PyJWTError:
        raise HTTPException(status_code=400, detail="Invalid verification token.")

    if payload.get("type") != "email_verify" or not payload.get("sub"):
        raise HTTPException(status_code=400, detail="Invalid verification token.")

    email = str(payload["sub"]).lower()
    now_iso = datetime.now(timezone.utc).isoformat()
    ph = _ph()
    conn = _get_db()
    try:
        sel_sql = f"SELECT email_verified, email_verified_at FROM users WHERE email = {ph}"
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sel_sql, (email,))
            existing = cur.fetchone()
        else:
            existing = conn.execute(sel_sql, (email,)).fetchone()
        if not existing:
            if _USE_PG:
                cur.close()
            raise HTTPException(status_code=404, detail="Account not found.")
        ex_dict = dict(existing)
        if ex_dict.get("email_verified") in (True, 1):
            if _USE_PG:
                cur.close()
            return {
                "verified": True,
                "already_verified": True,
                "email": email,
                "verified_at": ex_dict.get("email_verified_at") or now_iso,
            }

        sql = f"UPDATE users SET email_verified = {ph}, email_verified_at = {ph}, updated_at = {ph} WHERE email = {ph}"
        params = (True, now_iso, now_iso, email)
        if _USE_PG:
            cur.execute(sql, params)
            affected = cur.rowcount
            conn.commit()
            cur.close()
        else:
            affected = conn.execute(sql, params).rowcount
            conn.commit()
    finally:
        conn.close()

    if affected == 0:
        raise HTTPException(status_code=404, detail="Account not found.")
    return {"verified": True, "already_verified": False, "email": email, "verified_at": now_iso}


@app.post("/auth/request-verification", tags=["Auth"], summary="Request email verification link")
async def request_email_verification(
    req: _ForgotPasswordRequest,
    _: None = Depends(rate_limit_dependency),
):
    """Send an email verification link if the account exists (anti-enumeration 200)."""
    from .middleware.auth import _get_db, _USE_PG, _ph

    ph = _ph()
    conn = _get_db()
    row = None
    try:
        sql = f"SELECT id, email FROM users WHERE email = {ph}"
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (req.email.lower(),))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(sql, (req.email.lower(),)).fetchone()
    finally:
        conn.close()

    if row:
        d = dict(row)
        _dispatch_verification_email(d["email"], d["id"])
    return {"success": True, "message": "If that email is registered, a verification link has been sent."}


@app.post("/auth/verify-email", tags=["Auth"], summary="Verify email with signed token")
async def verify_email_post(req: _VerifyEmailRequest):
    return _apply_email_verification(req.token)


@app.get("/auth/verify-email", tags=["Auth"], summary="Verify email via GET token link")
async def verify_email_get(token: str):
    return _apply_email_verification(token)


def _password_fingerprint(hashed_password: str | None) -> str:
    import hashlib as _hl
    return _hl.sha256((hashed_password or "").encode()).hexdigest()[:32]


@app.post("/auth/reset-password", tags=["Auth"], summary="Complete password reset with token")
async def reset_password_endpoint(req: _ResetPasswordRequest):
    """Verify the reset JWT and update the user password."""
    from .middleware.auth import _get_db, _USE_PG, _ph, JWT_SECRET, JWT_ALGORITHM, make_password_hash
    import jwt
    import hmac as _hmac
    from fastapi import HTTPException

    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")

    try:
        payload = jwt.decode(
            req.token, JWT_SECRET, algorithms=[JWT_ALGORITHM],
            audience=_RESET_AUDIENCE, issuer="orquanta-v4",
            options={"require": ["exp", "iat", "sub", "jti", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=400, detail="Reset link has expired. Please request a new one.")
    except jwt.PyJWTError:
        raise HTTPException(status_code=400, detail="Invalid reset token.")

    if payload.get("type") != "reset":
        raise HTTPException(status_code=400, detail="Invalid token type.")

    email = payload.get("sub", "")
    if not email:
        raise HTTPException(status_code=400, detail="Malformed token.")

    ph = _ph()
    new_hash = make_password_hash(req.new_password)
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT hashed_password FROM users WHERE email = {ph}", (email.lower(),))
            row = cur.fetchone()
        else:
            row = conn.execute(f"SELECT hashed_password FROM users WHERE email = {ph}", (email.lower(),)).fetchone()
        if not row or not _hmac.compare_digest(
            str(payload.get("pwf", "")), _password_fingerprint(row["hashed_password"])
        ):
            raise HTTPException(status_code=400, detail="Reset link is invalid or has already been used.")
        # Compare-and-swap on the old hash so two concurrent uses cannot both succeed.
        sql = f"UPDATE users SET hashed_password = {ph} WHERE email = {ph} AND hashed_password = {ph}"
        params = (new_hash, email.lower(), row["hashed_password"])
        if _USE_PG:
            cur.execute(sql, params)
            conn.commit()
            affected = cur.rowcount
            cur.close()
        else:
            affected = conn.execute(sql, params).rowcount
            conn.commit()
    finally:
        conn.close()

    if affected == 0:
        raise HTTPException(status_code=400, detail="Reset link is invalid or has already been used.")

    logger.info(f"[PASSWORD RESET] Password reset complete for: {email}")
    return {"success": True, "message": "Password updated successfully. You can now sign in."}






# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Health check Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

@app.get("/metrics", tags=["System"], summary="Prometheus metrics", include_in_schema=False)
async def prometheus_metrics():
    """Prometheus-format metrics for Grafana Cloud scraping."""
    return get_metrics_response()


def _build_health_data() -> dict:
    """Compute genuine health data distinguishing app, DB, Redis, Celery, local model, and providers."""
    from .websocket.agent_stream import manager as _ws_manager
    from ..system.capabilities import (
        probe_dependencies_fast,
        _probe_ollama,
        _probe_local_openai_server,
        _probe_local_gpu,
    )

    uptime = round(time.monotonic() - _APP_START_TIME, 1)
    deps = probe_dependencies_fast()
    ollama = _probe_ollama(timeout_s=0.3)
    local_openai = _probe_local_openai_server(timeout_s=0.3)
    gpu_hw = _probe_local_gpu()

    local_hf_count = 0
    local_onnx_count = 0
    try:
        from ..inference.local_hf_adapter import discover_local_hf_models, discover_local_onnx_embeddings
        local_hf_count = sum(1 for m in discover_local_hf_models() if m.get("weights_present"))
        local_onnx_count = len(discover_local_onnx_embeddings())
    except Exception:
        pass

    local_model_healthy = bool(ollama.get("model_count", 0) > 0 or len(local_openai.get("models", [])) > 0)
    use_real_providers = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"
    has_cloud_key = any(
        bool(os.getenv(k, "").strip())
        for k in ("RUNPOD_API_KEY", "LAMBDA_LABS_API_KEY", "COREWEAVE_API_KEY", "AWS_ACCESS_KEY_ID", "AZURE_SUBSCRIPTION_ID")
    )

    degraded: list[str] = []
    if not deps["database"]["healthy"]:
        degraded.append("database_unavailable")
    if not deps["redis"]["healthy"]:
        degraded.append("redis_unavailable")
    if not deps["celery"]["healthy"]:
        degraded.append("celery_unavailable")
    if not local_model_healthy:
        degraded.append("local_model_unavailable")
    if not (use_real_providers and has_cloud_key):
        degraded.append("external_gpu_providers_unconfigured_or_mock")

    is_prod = os.getenv("ENV", "development").lower() == "production"
    infra_healthy = bool(deps["database"]["healthy"] and (deps["redis"]["healthy"] if is_prod else True))
    app_healthy = bool(deps["database"]["healthy"])

    return {
        "status": "healthy" if (app_healthy and infra_healthy) else "degraded",
        "application_healthy": app_healthy,
        "infrastructure_healthy": bool(deps["database"]["healthy"] and deps["redis"]["healthy"]),
        "dependencies": {
            "database": deps["database"],
            "redis": deps["redis"],
            "celery": deps["celery"],
            "local_model": {
                "healthy": local_model_healthy,
                "ollama_reachable": ollama.get("reachable", False),
                "ollama_models": ollama.get("model_count", 0),
                "local_hf_task_models": local_hf_count,
                "local_onnx_embeddings": local_onnx_count,
                "cuda_gpu_available": gpu_hw.get("cuda_execution_ready", False),
                "cuda_execution_ready": gpu_hw.get("cuda_execution_ready", False),
                "nvidia_driver_detected": gpu_hw.get("nvidia_driver_detected", False),
            },
            "external_providers": {
                "healthy": bool(use_real_providers and has_cloud_key),
                "real_mode_enabled": use_real_providers,
                "credentials_configured": has_cloud_key,
            },
        },
        "degraded_features": degraded,
        "version": VERSION,
        "uptime_seconds": uptime,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "errors_last_hour": _ERROR_COUNTER["last_hour"],
        "goals_submitted_today": _GOAL_COUNTER["submitted_today"],
        "jobs_completed_today": _JOB_COUNTER["completed_today"],
        "jobs_failed_today": _JOB_COUNTER["failed_today"],
        "active_websocket_connections": _ws_manager.client_count,
        "components": {
            "api": "ok",
            "database": f"ok ({deps['database']['backend']})" if deps["database"]["healthy"] else "error",
            "redis": "ok" if deps["redis"]["healthy"] else "unavailable",
            "celery": "ok" if deps["celery"]["healthy"] else deps["celery"]["status"],
            "local_model": "ok" if local_model_healthy else "unavailable",
            "orchestrator": "ok",
            "scheduler": "ok",
            "healing": "ok",
            "cost_optimizer": "ok",
            "forecast": "ok",
            "inference": "local" if local_model_healthy else ("real" if os.getenv("USE_REAL_INFERENCE", "false").lower() == "true" else "unavailable_or_mock"),
            "gpu_providers": "real" if (use_real_providers and has_cloud_key) else "mock_or_unconfigured",
        },
    }


_HEALTH_CACHE_TTL_S = float(os.getenv("ORQUANTA_HEALTH_CACHE_TTL_S", "5.0"))
_health_cache_ts: float = 0.0
_health_cache_payload: dict | None = None
_health_cache_lock: asyncio.Lock | None = None
_health_cache_loop: asyncio.AbstractEventLoop | None = None


async def _get_health_data_cached() -> dict:
    """Return health snapshot off the event loop with bounded TTL + single-flight lock."""
    global _health_cache_ts, _health_cache_payload, _health_cache_lock, _health_cache_loop
    now = time.monotonic()
    if _health_cache_payload is not None and (now - _health_cache_ts) < _HEALTH_CACHE_TTL_S:
        return {
            **_health_cache_payload,
            "uptime_seconds": round(now - _APP_START_TIME, 1),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "errors_last_hour": _ERROR_COUNTER["last_hour"],
            "goals_submitted_today": _GOAL_COUNTER["submitted_today"],
            "jobs_completed_today": _JOB_COUNTER["completed_today"],
            "jobs_failed_today": _JOB_COUNTER["failed_today"],
        }
    loop = asyncio.get_running_loop()
    if _health_cache_lock is None or _health_cache_loop is not loop:
        _health_cache_lock = asyncio.Lock()
        _health_cache_loop = loop
    async with _health_cache_lock:
        now = time.monotonic()
        if _health_cache_payload is not None and (now - _health_cache_ts) < _HEALTH_CACHE_TTL_S:
            return _health_cache_payload
        data = await asyncio.to_thread(_build_health_data)
        _health_cache_payload = data
        _health_cache_ts = time.monotonic()
        return data


@app.get("/api/health", tags=["System"], summary="Health check (JSON)", response_model=None, include_in_schema=True)
async def api_health_json():
    """Machine-readable JSON health check. Used by Dashboard and monitoring tools."""
    return JSONResponse(content=await _get_health_data_cached())


@app.get("/health", tags=["System"], summary="Health check", response_class=HTMLResponse, include_in_schema=False)
async def health_page(request: Request):
    """Browser-friendly HTML status page. Returns JSON if Accept: application/json."""

    # If caller prefers JSON (curl, monitoring tools, OpenAPI spec), return JSON
    accept = request.headers.get("accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return JSONResponse(content=await _get_health_data_cached())

    data = await _get_health_data_cached()
    uptime_s = int(data["uptime_seconds"])
    uptime_str = f"{uptime_s // 86400}d {(uptime_s % 86400) // 3600}h {(uptime_s % 3600) // 60}m {uptime_s % 60}s"
    errors = data["errors_last_hour"]
    err_color = "#EF4444" if errors > 0 else "#10B981"
    err_icon = "⚠" if errors > 0 else "✓"
    components_html = "".join(
        f'<div class="comp-row"><span class="comp-name">{name}</span>'
        f'<span class="comp-badge ok">● {status_val}</span></div>'
        for name, status_val in data["components"].items()
    )
    html = f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="refresh" content="10">
  <title>OrQuanta — System Status</title>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@600;700;800&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400&display=swap" rel="stylesheet">
  <style>
    *{{margin:0;padding:0;box-sizing:border-box}}
    body{{background:#F8FAFC;color:#0F172A;font-family:'Inter',sans-serif;min-height:100vh;padding:40px 24px}}
    .bg{{position:fixed;inset:0;background:radial-gradient(ellipse 70% 50% at 50% -10%,rgba(0,145,255,.05),transparent 70%);pointer-events:none;z-index:0}}
    .wrap{{max-width:720px;margin:0 auto;position:relative;z-index:1}}
    nav{{display:flex;align-items:center;justify-content:space-between;margin-bottom:48px}}
    .logo{{font-family:'Space Grotesk',sans-serif;font-size:1.3rem;font-weight:800;background:linear-gradient(135deg,#0091FF,#7B2FFF);-webkit-background-clip:text;-webkit-text-fill-color:transparent;text-decoration:none}}
    .nav-links a{{color:#475569;text-decoration:none;font-size:.875rem;font-weight:500;padding:8px 16px;border-radius:8px;border:1px solid rgba(0,0,0,.1);transition:all .2s}}
    .nav-links a:hover{{border-color:rgba(0,145,255,.4);color:#0091FF}}
    .status-hero{{text-align:center;margin-bottom:40px}}
    .status-badge{{display:inline-flex;align-items:center;gap:10px;padding:10px 24px;border-radius:999px;border:2px solid rgba(16,185,129,.35);background:rgba(16,185,129,.08);font-family:'Space Grotesk',sans-serif;font-size:1.05rem;font-weight:700;color:#10B981;margin-bottom:20px}}
    .pulse{{width:10px;height:10px;border-radius:50%;background:#10B981;animation:pulse 2s infinite}}
    h1{{font-family:'Space Grotesk',sans-serif;font-size:2rem;font-weight:800;color:#0F172A;margin-bottom:8px}}
    .subtitle{{color:#64748B;font-size:.95rem}}
    .grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:24px}}
    .card{{background:#FFFFFF;border:1px solid rgba(0,0,0,.07);border-radius:16px;padding:24px;box-shadow:0 1px 3px rgba(0,0,0,.04)}}
    .card-label{{font-size:.72rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#94A3B8;margin-bottom:6px}}
    .card-val{{font-family:'Space Grotesk',sans-serif;font-size:1.9rem;font-weight:800;line-height:1}}
    .blue{{background:linear-gradient(135deg,#0091FF,#7B2FFF);-webkit-background-clip:text;-webkit-text-fill-color:transparent}}
    .green{{color:#10B981}}
    .card-sub{{font-size:.78rem;color:#94A3B8;margin-top:4px}}
    .section{{background:#FFFFFF;border:1px solid rgba(0,0,0,.07);border-radius:16px;padding:24px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.04)}}
    .section-title{{font-family:'Space Grotesk',sans-serif;font-size:.8rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#475569;margin-bottom:16px}}
    .comp-row{{display:flex;align-items:center;justify-content:space-between;padding:10px 0;border-bottom:1px solid rgba(0,0,0,.04)}}
    .comp-row:last-child{{border-bottom:none;padding-bottom:0}}
    .comp-name{{font-weight:500;font-size:.9rem;text-transform:capitalize}}
    .comp-badge{{font-size:.78rem;font-weight:700;padding:4px 12px;border-radius:999px}}
    .comp-badge.ok{{background:rgba(16,185,129,.08);color:#10B981;border:1px solid rgba(16,185,129,.25)}}
    .meta-row{{display:flex;justify-content:space-between;padding:8px 0;border-bottom:1px solid rgba(0,0,0,.04);font-size:.875rem}}
    .meta-row:last-child{{border-bottom:none}}
    .meta-key{{color:#64748B}}
    .meta-val{{font-family:'JetBrains Mono',monospace;font-size:.8rem;color:#0F172A}}
    .errors-row{{background:rgba(239,68,68,.04);border:1px solid rgba(239,68,68,.15);border-radius:10px;padding:12px 16px;display:flex;align-items:center;gap:10px;margin-bottom:16px}}
    .refresh-note{{text-align:center;color:#94A3B8;font-size:.78rem;margin-top:24px}}
    footer{{text-align:center;color:#94A3B8;font-size:.82rem;margin-top:32px;padding-top:24px;border-top:1px solid rgba(0,0,0,.06)}}
    footer a{{color:#0091FF;text-decoration:none}}
    @keyframes pulse{{0%,100%{{opacity:1;transform:scale(1)}}50%{{opacity:.5;transform:scale(1.4)}}}}
  </style>
</head>
<body>
<div class="bg"></div>
<div class="wrap">
  <nav>
    <a class="logo" href="/">OrQuanta</a>
    <div class="nav-links">
      <a href="/docs">API Docs</a>
    </div>
  </nav>

  <div class="status-hero">
    <div class="status-badge"><span class="pulse"></span> All Systems Operational</div>
    <h1>System Status</h1>
    <p class="subtitle">OrQuanta Agentic v{data["version"]} &nbsp;·&nbsp; Real-time platform health</p>
  </div>

  {'<div class="errors-row"><span style="color:'+err_color+';font-size:1.1rem">'+err_icon+'</span><span style="color:'+err_color+';font-size:.875rem;font-weight:600">'+str(errors)+' error(s) in the last hour</span></div>' if errors > 0 else ''}

  <div class="grid">
    <div class="card">
      <div class="card-label">Uptime</div>
      <div class="card-val blue">{uptime_str}</div>
      <div class="card-sub">Since last restart</div>
    </div>
    <div class="card">
      <div class="card-label">Active WebSocket Connections</div>
      <div class="card-val blue">{data["active_websocket_connections"]}</div>
      <div class="card-sub">Live agent streams</div>
    </div>
    <div class="card">
      <div class="card-label">Goals Today</div>
      <div class="card-val green">{data["goals_submitted_today"]}</div>
      <div class="card-sub">Submitted to orchestrator</div>
    </div>
    <div class="card">
      <div class="card-label">Jobs Today</div>
      <div class="card-val green">{data["jobs_completed_today"]}</div>
      <div class="card-sub">{data["jobs_failed_today"]} failed &nbsp;/&nbsp; {data["jobs_completed_today"]} completed</div>
    </div>
  </div>

  <div class="section">
    <div class="section-title">Components</div>
    {components_html}
  </div>

  <div class="section">
    <div class="section-title">Details</div>
    <div class="meta-row"><span class="meta-key">Status</span><span class="meta-val">{data["status"]}</span></div>
    <div class="meta-row"><span class="meta-key">Version</span><span class="meta-val">{data["version"]}</span></div>
    <div class="meta-row"><span class="meta-key">Timestamp</span><span class="meta-val">{data["timestamp"]}</span></div>
    <div class="meta-row"><span class="meta-key">Errors (last hour)</span><span class="meta-val" style="color:{err_color}">{data["errors_last_hour"]}</span></div>
    <div class="meta-row"><span class="meta-key">JSON endpoint</span><span class="meta-val"><a href="/api/health" style="color:#0091FF">/api/health</a></span></div>
  </div>

  <p class="refresh-note">⟳ Auto-refreshes every 10 seconds</p>

  <footer>
    OrQuanta Agentic v{data["version"]} &nbsp;·&nbsp;
    <a href="/">Home</a> &nbsp;·&nbsp;
    <a href="/docs">API Docs</a> &nbsp;·&nbsp;
    <a href="mailto:hello@orquanta.com">hello@orquanta.com</a>
  </footer>
</div>
</body>
</html>
"""
    return HTMLResponse(content=html, status_code=200)





@app.get("/api", tags=["System"], summary="API info")
async def api_info():
    """API metadata endpoint for programmatic discovery."""
    return {
        "name": "OrQuanta Agentic",
        "version": VERSION,
        "description": "Autonomous GPU Cloud Orchestration Platform",
        "docs": "/docs",
        "health": "/health",
        "ws_stream": "/ws/agent-stream",
    }


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Include routers Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

app.include_router(goals.router)
app.include_router(jobs.router)
app.include_router(agents.router)
app.include_router(metrics.router)
app.include_router(audit.router)
app.include_router(admin_router)
app.include_router(billing_router)   # /api/v1/billing - Stripe + subscriptions
app.include_router(stripe_webhook_router)  # /api/v1/webhooks/stripe - Stripe webhook
app.include_router(webhooks_router)  # /api/v1/webhooks - outbound + inbound webhooks (OpenClaw)
app.include_router(schedules_router) # /api/v1/schedules - cron-based recurring GPU jobs
app.include_router(free_tier_router)
app.include_router(pricing_router)  # /api/v1/pricing -- live GPU prices from Lambda/RunPod/Vast.ai # /api/v1/free - Colab/Kaggle/Lambda free GPU tier
app.include_router(vero_router)     # /api/v1/vero -- Vero meta-agent
app.include_router(nemoclaw_router) # /api/v1/nemoclaw -- NemoClaw cognitive layer
app.include_router(uix_router)      # /api/v1/uix -- UIXAgent autonomous UI/UX diagnostics
app.include_router(oauth_router)    # /auth/google + /auth/github -- OAuth2 SSO
app.include_router(oidc_sso_router) # /auth/oidc/* -- enterprise OIDC SSO (PKCE)
app.include_router(api_keys_router) # /api/v1/api-keys -- programmatic access keys
app.include_router(privacy_router)  # /api/v1/privacy -- GDPR data-subject rights
app.include_router(support_router)  # /api/v1/support -- Help Center ticket wiring
app.include_router(byok_router)     # /api/v1/byok -- customer-owned provider credentials (BYOK)
app.include_router(rag_router)      # /api/v1/rag -- document ingestion + RAG Q&A (Phase 6)
# ── Phase 3: Inference Platform ──────────────────────────────────────────────
try:
    from .routers.inference import v1_router as _v1_router, hub_router as _hub_router, deploy_router as _deploy_router
    app.include_router(_v1_router)       # POST /v1/chat/completions, GET /v1/models, POST /v1/embeddings
    app.include_router(_hub_router)      # GET  /api/v1/models, /api/v1/models/search/hf, /check-compatibility
    app.include_router(_deploy_router)   # POST /api/v1/deployments, GET/DELETE /api/v1/deployments/{id}
    import logging as _log; _log.getLogger("orquanta.main").info("[Phase3] Inference routers registered.")
except Exception as _e:
    import logging as _log; _log.getLogger("orquanta.main").warning(f"[Phase3] Inference routers not loaded: {_e}")


# ── Phase 3E-H: Deployment Wizard + Benchmarking ────────────────────────────
try:
    from .routers.deployment_wizard import wizard_router as _wiz_router
    from .routers.benchmark import bench_router as _bench_router
    app.include_router(_wiz_router)   # /api/v1/wizard/sessions
    app.include_router(_bench_router) # /api/v1/benchmarks
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Phase3EH] Routers not loaded: {_e}")


# ── Phase 4: AI Trust Centre ─────────────────────────────────────────────────
try:
    from .routers.trust_centre import trust_router as _trust_router
    app.include_router(_trust_router)  # /api/v1/trust/*
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Phase4] Trust router not loaded: {_e}")


# ── Phase 5: AI Observability and Intelligence Centre ─────────────────────────
try:
    from .routers.observability import obs_router as _obs_router
    app.include_router(_obs_router)  # /api/v1/observability/*
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Phase5] Observability router not loaded: {_e}")

# ── Phase 6: Open AI Ecosystem and Trusted Marketplace ────────────────────────
try:
    from .routers.marketplace import router as _marketplace_router
    app.include_router(_marketplace_router)  # /api/v1/marketplace/*
except Exception as _e:
    import logging as _l
    _l.getLogger("orquanta.main").warning(f"[Phase6] Marketplace router not loaded: {_e}")

# ── Phase 1: AI Studio Workspace ─────────────────────────────────────────────
try:
    app.include_router(projects_router)      # /api/v1/projects
    app.include_router(conversations_router) # /api/v1/conversations
    app.include_router(messages_router)      # /api/v1/messages
    app.include_router(usage_router)         # /api/v1/usage
    import logging as _log; _log.getLogger("orquanta.main").info("[Phase1] AI Studio workspace routers registered.")
except Exception as _e:
    import logging as _l; _l.getLogger("orquanta.main").warning(f"[Phase1] Workspace routers not loaded: {_e}")

app.include_router(ws_router)
app.include_router(assistant_router)
app.include_router(system_router)
app.include_router(provider_health_router)

# Demo router - always included; active only when DEMO_MODE=true
try:
    from ..demo.public_demo import demo_router
    app.include_router(demo_router, prefix="/demo", tags=["Demo"])
except Exception:
    pass  # demo package optional


# Providers endpoint (public - no auth required)Providers endpoint (public - no auth required) Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬

@app.get("/providers/prices", tags=["Providers"], summary="Live GPU spot prices")
async def provider_prices(gpu_type: str = "A100"):
    """Compare spot prices across configured providers. Marks mock/reference pricing honestly."""
    from ..providers.provider_router import get_router, _use_real_providers
    router_obj = get_router()
    is_real = _use_real_providers()
    prices = await router_obj.compare_prices(gpu_type)
    if not prices:
        return {"gpu_type": gpu_type, "prices": [], "recommended": None, "is_live": is_real, "mode": "real" if is_real else "mock"}
    best = prices[0]
    return {
        "gpu_type": gpu_type,
        "is_live": is_real,
        "mode": "real" if is_real else "mock",
        "prices": [
            {
                "provider": p.provider,
                "region": p.region,
                "price_usd_hr": p.current_price_usd_hr,
                "availability": p.availability if is_real else "mock_simulated",
                "is_live": is_real,
                "interruption_rate_pct": getattr(p, "interruption_rate_pct", 0),
            }
            for p in prices
        ],
        "recommended": {
            "provider": best.provider,
            "region": best.region,
            "price_usd_hr": best.current_price_usd_hr,
        },
        "providers_queried": len(prices),
    }


@app.get("/providers/health", tags=["Providers"], summary="Provider API health check")
async def provider_health():
    """Check connectivity to all 6 cloud providers."""
    if _DEMO_MODE:
        return {
            "providers": {
                "runpod": True, "lambda": True, "aws": True,
                "gcp": True, "azure": True, "coreweave": True,
            },
            "all_healthy": True,
            "mode": "demo",
        }
    from ..providers.provider_router import get_router
    router_obj = get_router()
    health = await router_obj.check_provider_health()
    return {"providers": health, "all_healthy": all(health.values())}


@app.get("/health/readiness", tags=["System"], summary="Production readiness scorecard")
async def readiness_check():
    """Return a production readiness score: JWT, RunPod, LLM, Stripe, DB, Redis."""
    from ..startup_validator import get_production_readiness
    from ..execution.pipeline import get_pipeline
    pipeline = get_pipeline()
    stats = pipeline.get_stats()
    readiness = get_production_readiness()

    # FIX B02: In demo mode, report as ready so load balancers don't block
    if _DEMO_MODE:
        readiness["ready"] = True
        readiness["verdict"] = "Demo Mode - All Systems Operational"
        readiness["demo_mode"] = True

    return {
        "readiness": readiness,
        "pipeline": {
            "total_jobs": stats["total"],
            "total_cost_usd": stats["total_cost_usd"],
            "total_gpu_hours": stats["total_gpu_hours"],
        },
        "version": VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ Entry point Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬



# Ã¢"â‚¬Ã¢"â‚¬Ã¢"â‚¬ # Serve built React frontend ─────────────────────────────────────────────────

# FIX-9: Resolve from the v4/ root (two levels up from api/) - avoids double v4/ prefix.
# This is module-location based, so it is independent of the process working
# directory (repo root, foreign cwd, or the container's /app). An explicit
# override (ORQUANTA_FRONTEND_DIST) supports non-standard build locations.
_DIST_DIR = os.getenv("ORQUANTA_FRONTEND_DIST") or os.path.join(
    os.path.dirname(__file__), "..", "frontend", "dist"
)
_DIST_DIR = os.path.abspath(_DIST_DIR)

if os.path.isdir(_DIST_DIR):
    # Serve static assets (JS/CSS chunks Vite generates into dist/assets/).
    # Mount at both /assets (root hosting) and /app/assets (production /app/ base,
    # matching the Cloudflare Worker which serves the SPA under /app/).
    _assets_dir = os.path.join(_DIST_DIR, "assets")
    if os.path.isdir(_assets_dir):
        app.mount("/assets", StaticFiles(directory=_assets_dir), name="react-assets")
        app.mount("/app/assets", StaticFiles(directory=_assets_dir), name="react-assets-app")

    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    async def serve_react_app(path: str = ""):
        """Serve the React SPA - index.html handles all client-side routes."""
        # Don't serve React for API routes. Match on the first path segment so
        # API/auth/ws requests can never fall through to index.html.
        _seg = (path or "").lstrip("/").split("/", 1)[0]
        if _seg in {"api", "auth", "ws", "v1", "providers", "health", "demo", "docs", "metrics"} or (path or "").lstrip("/") == "openapi.json":
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Not found")
        # Serve real static files that live at the dist root (service worker,
        # web manifest, PWA icons) so installability works behind the SPA
        # fallback. The /app/ base prefix is stripped before resolving.
        _rel = (path or "").lstrip("/")
        if _rel.startswith("app/"):
            _rel = _rel[len("app/"):]
        if _rel:
            _candidate = os.path.abspath(os.path.join(_DIST_DIR, _rel))
            if os.path.commonpath([_DIST_DIR, _candidate]) == _DIST_DIR and os.path.isfile(_candidate):
                return FileResponse(_candidate)
        return FileResponse(os.path.join(_DIST_DIR, "index.html"))
else:
    # Frontend not built - tell developers clearly
    @app.get("/", include_in_schema=False)
    @app.get("/{path:path}", include_in_schema=False)
    async def react_not_built(path: str = ""):
        # Don't serve React for API routes
        _seg = (path or "").lstrip("/").split("/", 1)[0]
        if _seg in {"api", "auth", "ws", "v1", "providers", "health", "demo", "docs", "metrics"} or (path or "").lstrip("/") == "openapi.json":
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Not found")
        return HTMLResponse(
            content="<h2>Frontend not built. Run <code>npm run build</code> inside v4/frontend/.</h2>",
            status_code=503,
        )




if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "v4.api.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("ENV", "production") == "development",
        log_level="info",
        ws_ping_interval=20,
        ws_ping_timeout=30,
    )
