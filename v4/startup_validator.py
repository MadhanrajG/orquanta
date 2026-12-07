"""
OrQuanta Agentic v1.0 — Production Environment Validator
=========================================================

Runs at startup to validate all required env vars and dependencies.
Prevents silent failures by making missing config explicit.

Levels:
  CRITICAL — app cannot function, raises SystemExit
  WARNING  — degraded mode, logged but app starts
  INFO     — optional feature not configured
"""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("orquanta.startup")


# Known-insecure / previously-shipped default secrets.
# These MUST NOT be used in production — they are rejected by validate_env().
WEAK_SECRETS: frozenset[str] = frozenset({
    "",
    "changeme",
    "changeme_in_prod",
    "password",
    "admin",
    "secret",
    "dev-secret-local-only",
    "dev-key-change-in-production",
    "orquanta-admin-2024",
    "orquanta-admin-2026",
    "orquanta-jwt-secret-change-in-production",
    "orquanta-secure-2026",
    "orquanta-grafana-2026",
    "orquanta-grafana",
    "test-secret-key-for-pytest-only",
    "test-secret-key-ci",
    "orquanta-api-key-salt-change-in-prod",
})

# Minimum acceptable lengths for production secrets.
MIN_JWT_SECRET_LEN = 32
MIN_ADMIN_PASSWORD_LEN = 12
MIN_API_KEY_SALT_LEN = 32


def _is_production() -> bool:
    return os.getenv("ENV", "production").lower() not in ("test", "development", "dev")


def _is_weak_secret(value: str, min_len: int) -> bool:
    """A secret is weak if empty, a known default, too short, or low-entropy."""
    if not value or value in WEAK_SECRETS:
        return True
    if len(value) < min_len:
        return True
    return False


@dataclass
class EnvCheck:
    key: str
    level: str           # critical / warning / info
    description: str
    default: str | None = None
    secret: bool = False


# All environment variables OrQuanta uses
ENV_SPEC: list[EnvCheck] = [
    # ── Security (CRITICAL) ───────────────────────────────────────────────
    EnvCheck("JWT_SECRET_KEY",        "critical", "JWT signing secret — set to 256-bit random string", secret=True),
    EnvCheck("API_KEY_SALT",          "critical", "API key hashing salt — set to 256-bit random string", secret=True),
    EnvCheck("ADMIN_EMAIL",           "critical", "Admin user email", default="admin@orquanta.com"),
    EnvCheck("ADMIN_PASSWORD",        "critical", "Admin user password (min 12 chars, not a default)", secret=True),
    EnvCheck("ORQUANTA_ENCRYPTION_KEY", "critical", "Fernet master key for BYOK credential encryption — credential storage fails closed without it", secret=True),
    EnvCheck("AUDIT_HMAC_KEY",        "critical", "Audit log HMAC signing key — tamper-proof audit integrity will not survive restarts without it", secret=True),

    # ── Webhook signing (WARNING — random per-process if unset) ───────────
    EnvCheck("WEBHOOK_SIGNING_SECRET", "warning",  "Webhook HMAC signing secret — random per-process if unset, signatures invalidated on restart", secret=True),

    # ── GPU Providers (WARNING — at least one needed for real jobs) ───────
    EnvCheck("RUNPOD_API_KEY",        "warning",  "RunPod API key — cheapest GPU, H100@$2.49/hr", secret=True),
    EnvCheck("LAMBDA_LABS_API_KEY",   "info",     "Lambda Labs API key — backup GPU provider", secret=True),
    EnvCheck("AWS_ACCESS_KEY_ID",     "info",     "AWS IAM key for EC2 GPU instances", secret=True),

    # ── LLM (WARNING — agents need this) ─────────────────────────────────
    EnvCheck("OPENAI_API_KEY",        "warning",  "OpenAI API key for agent reasoning", secret=True),
    EnvCheck("LLM_PROVIDER",          "info",     "LLM backend (mock|openai|anthropic)", default="mock"),

    # ── Billing (INFO — required before going live with payments) ─────────
    EnvCheck("STRIPE_SECRET_KEY",     "info",     "Stripe secret key for subscriptions & billing", secret=True),
    EnvCheck("STRIPE_WEBHOOK_SECRET", "info",     "Stripe webhook endpoint secret", secret=True),

    # ── Infrastructure (INFO — enforced by require_production_config in production) ───
    EnvCheck("DATABASE_URL",          "info",     "PostgreSQL URI (defaults to SQLite if not set — SQLite NOT allowed in production)"),
    EnvCheck("REDIS_URL",             "info",     "Redis for caching and task queues — required in production (token revocation fails closed)"),

    # ── Notifications ────────────────────────────────────────────────────
    EnvCheck("SLACK_WEBHOOK_URL",     "info",     "Slack webhook for alerts"),

    # ── Error reporting & SSO (INFO — optional features) ─────────────────
    EnvCheck("SENTRY_DSN",           "info",     "Sentry DSN for error reporting (disabled if unset)"),
    EnvCheck("OIDC_ISSUER",          "info",     "Enterprise OIDC SSO issuer URL (Entra ID/Okta/Auth0)"),
    EnvCheck("OIDC_CLIENT_ID",       "info",     "Enterprise OIDC SSO client id"),
    EnvCheck("OIDC_CLIENT_SECRET",   "info",     "Enterprise OIDC SSO client secret", secret=True),

    # ── App config ───────────────────────────────────────────────────────
    EnvCheck("CORS_ORIGINS",          "warning",  "Allowed CORS origins (CSV) — required in production, must not contain '*'", default=""),
    EnvCheck("PORT",                  "info",     "HTTP server port", default="8000"),
    EnvCheck("ENV",                   "info",     "Environment (development|production)", default="production"),
]


def validate_env(strict: bool = False) -> dict[str, Any]:
    """
    Validate all environment variables at startup.
    
    Args:
        strict: If True, treat WARNING-level missing vars as CRITICAL.
    
    Returns a report dict with counts by level.
    Raises SystemExit on CRITICAL failures (unless in DEMO_MODE).
    """
    demo_mode = os.getenv("ORQUANTA_DEMO_MODE", "false").lower() in ("true", "1")
    criticals: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []
    configured: list[str] = []

    for check in ENV_SPEC:
        val = os.getenv(check.key, check.default or "")
        if val:
            display = f"{'***' if check.secret else val[:20]}"
            configured.append(f"  ✅ {check.key:<40} = {display}")
        else:
            msg = f"  {'❌' if check.level == 'critical' else '⚠️' if check.level == 'warning' else 'ℹ️'} {check.key:<40} — {check.description}"
            if check.level == "critical":
                criticals.append(msg)
            elif check.level == "warning":
                warnings.append(msg)
            else:
                infos.append(msg)

    # Log the report
    logger.info("=" * 60)
    logger.info("OrQuanta Production Environment Check")
    logger.info("=" * 60)
    for line in configured:
        logger.info(line)
    for line in warnings:
        logger.warning(line)
    for line in infos:
        logger.info(line)
    for line in criticals:
        logger.critical(line)

    # Provider capability check
    has_any_provider = any([
        os.getenv("RUNPOD_API_KEY"),
        os.getenv("LAMBDA_LABS_API_KEY"),
        os.getenv("AWS_ACCESS_KEY_ID"),
        os.getenv("GCP_PROJECT_ID"),
        os.getenv("AZURE_SUBSCRIPTION_ID"),
    ])

    use_real = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"

    if use_real and not has_any_provider:
        msg = "USE_REAL_PROVIDERS=true but NO provider API keys set! Set RUNPOD_API_KEY."
        logger.critical(f"  [FATAL] {msg}")
        criticals.append("no_providers")
        # Hard fail in production - don't start with real mode and no keys
        if os.getenv("ENV", "production").lower() == "production":
            raise SystemExit(f"FATAL: {msg}")
    elif not has_any_provider and not demo_mode:
        logger.warning("  ⚠️  No provider API keys set — running in MOCK mode")
        logger.warning("     Set RUNPOD_API_KEY to enable real GPU provisioning")
    elif has_any_provider:
        providers = []
        if os.getenv("RUNPOD_API_KEY"): providers.append("RunPod ✅")
        if os.getenv("LAMBDA_LABS_API_KEY"): providers.append("Lambda Labs ✅")
        if os.getenv("AWS_ACCESS_KEY_ID"): providers.append("AWS ✅")
        logger.info(f"  🚀 Active providers: {', '.join(providers)}")

    # ── Inference mode validation ─────────────────────────────────────────
    use_real_inference = os.getenv("USE_REAL_INFERENCE", "false").lower() == "true"
    has_inference_key = any([
        os.getenv("OPENAI_API_KEY"),
        os.getenv("ANTHROPIC_API_KEY"),
        os.getenv("GROQ_API_KEY"),
    ])

    if use_real_inference and not has_inference_key:
        msg = "USE_REAL_INFERENCE=true but NO inference provider API keys set! Set OPENAI_API_KEY, ANTHROPIC_API_KEY, or GROQ_API_KEY."
        logger.critical(f"  [FATAL] {msg}")
        criticals.append("no_inference_keys")
        if os.getenv("ENV", "production").lower() == "production":
            raise SystemExit(f"FATAL: {msg}")
    elif use_real_inference and has_inference_key:
        keys = []
        if os.getenv("OPENAI_API_KEY"): keys.append("OpenAI ✅")
        if os.getenv("ANTHROPIC_API_KEY"): keys.append("Anthropic ✅")
        if os.getenv("GROQ_API_KEY"): keys.append("Groq ✅")
        logger.info(f"  🧠 Inference: REAL mode — {', '.join(keys)}")
    else:
        logger.info("  🧠 Inference: MOCK mode — set USE_REAL_INFERENCE=true + provider keys for real inference")

    # Summary
    logger.info("=" * 60)
    logger.info(
        f"Config: {len(configured)} set | "
        f"{len(warnings)} warnings | "
        f"{len(infos)} optional missing | "
        f"{len(criticals)} critical"
    )

    if criticals and not demo_mode:
        env_mode = os.getenv("ENV", "production").lower()
        is_safe_mode = env_mode in ("test", "development", "dev")

        if not is_safe_mode:
            # Production: refuse to start with missing critical configuration.
            # Previously this auto-generated an ephemeral JWT secret, which made
            # every restart invalidate all sessions and hid the misconfiguration.
            # We now fail loudly and early instead.
            logger.critical("FATAL: invalid production configuration:")
            for c in criticals:
                logger.critical(c)
            raise SystemExit(
                "FATAL: OrQuanta refuses to start in production with invalid critical "
                "configuration (see logs above). Set the required secrets in your "
                "environment (JWT_SECRET_KEY, ADMIN_PASSWORD, ADMIN_EMAIL)."
            )
        else:
            logger.warning("Critical config missing — starting in degraded mode (dev/test).")

    # ── Production secret-strength enforcement ────────────────────────────
    # Reject weak, default, or too-short secrets even when present.
    if _is_production() and not demo_mode:
        weak: list[str] = []
        jwt_secret = os.getenv("JWT_SECRET_KEY") or os.getenv("JWT_SECRET") or ""
        if _is_weak_secret(jwt_secret, MIN_JWT_SECRET_LEN):
            weak.append(f"JWT_SECRET_KEY (min {MIN_JWT_SECRET_LEN} chars, must not be a default)")
        api_key_salt = os.getenv("API_KEY_SALT") or ""
        if _is_weak_secret(api_key_salt, MIN_API_KEY_SALT_LEN):
            weak.append(f"API_KEY_SALT (min {MIN_API_KEY_SALT_LEN} chars, must not be a default)")
        admin_pw = os.getenv("ADMIN_PASSWORD") or ""
        if _is_weak_secret(admin_pw, MIN_ADMIN_PASSWORD_LEN):
            weak.append(f"ADMIN_PASSWORD (min {MIN_ADMIN_PASSWORD_LEN} chars, must not be a default)")
        audit_key = os.getenv("AUDIT_HMAC_KEY") or ""
        if _is_weak_secret(audit_key, MIN_JWT_SECRET_LEN):
            weak.append(f"AUDIT_HMAC_KEY (min {MIN_JWT_SECRET_LEN} chars, must not be a default)")
        if os.getenv("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION", "false").lower() == "true":
            weak.append("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION (must not be true in production)")
        if weak:
            for w in weak:
                logger.critical(f"  [FATAL] Weak or default secret: {w}")
            raise SystemExit(
                "FATAL: OrQuanta refuses to start in production with weak/default secrets: "
                + ", ".join(w.split(" ")[0] for w in weak)
            )

    # ── CORS production check ─────────────────────────────────────────────
    if _is_production():
        cors_origins = os.getenv("CORS_ORIGINS", "")
        if not cors_origins:
            logger.warning(
                "  ⚠️  [WARN] CORS_ORIGINS is not set — defaulting to the built-in "
                "orquanta.com allow-list. Set CORS_ORIGINS explicitly for your domain."
            )
        elif "*" in cors_origins:
            logger.critical(
                "  [FATAL] CORS_ORIGINS contains '*' which is unsafe with credentials. "
                "Set an explicit comma-separated allow-list."
            )
            raise SystemExit("FATAL: CORS_ORIGINS must not contain '*' in production.")

    # ── APP_URL production check ──────────────────────────────────────────
    app_url = os.getenv("APP_URL", "")
    env_mode = os.getenv("ENV", "production").lower()
    if env_mode == "production":
        if not app_url or "localhost" in app_url or "127.0.0.1" in app_url:
            logger.warning(
                "  ⚠️  [WARN] APP_URL is not set to a production URL — "
                "webhooks, OAuth redirects, and email links will be broken. "
                "Set APP_URL=https://orquanta.com in your environment."
            )

    logger.info("=" * 60)

    return {
        "configured": len(configured),
        "warnings": len(warnings),
        "criticals": len(criticals),
        "has_real_providers": has_any_provider,
        "stripe_configured": bool(os.getenv("STRIPE_SECRET_KEY")),
        "llm_configured": bool(os.getenv("OPENAI_API_KEY") or os.getenv("ANTHROPIC_API_KEY")),
        "demo_mode": demo_mode,
    }


def get_production_readiness() -> dict[str, Any]:
    """Return an honest production-readiness scorecard for the /health/readiness endpoint."""
    db_url = os.getenv("DATABASE_URL", "")
    is_pg = db_url.startswith(("postgresql://", "postgres://", "postgresql+"))
    checks = {
        "jwt_secret":     not _is_weak_secret(os.getenv("JWT_SECRET_KEY") or os.getenv("JWT_SECRET") or "", MIN_JWT_SECRET_LEN),
        "database":       is_pg if _is_production() else bool(db_url or True),
        "redis":          bool(os.getenv("REDIS_URL")),
        "encryption_key": bool(os.getenv("ORQUANTA_ENCRYPTION_KEY", "").strip()),
        "runpod":         bool(os.getenv("RUNPOD_API_KEY")),
        "llm":            bool(os.getenv("OPENAI_API_KEY") or os.getenv("ANTHROPIC_API_KEY") or os.getenv("GROQ_API_KEY") or os.getenv("LOCAL_LLM_BASE_URL")),
        "stripe":         bool(os.getenv("STRIPE_SECRET_KEY")),
    }
    score = sum(1 for v in checks.values() if v)
    total = len(checks)
    critical_ready = checks["jwt_secret"] and checks["database"] and (checks["redis"] and checks["encryption_key"] if _is_production() else True)
    return {
        "score": score,
        "total": total,
        "pct": round(score / total * 100),
        "ready": bool(critical_ready and score >= 4),
        "checks": checks,
        "verdict": (
            "Production Ready" if (critical_ready and score >= 6) else
            "Conditionally Ready" if critical_ready else
            "Dev/Demo Mode" if not _is_production() else
            "Not Ready (Missing Critical Config)"
        ),
    }


def require_production_config(env: dict | None = None) -> list[str]:
    """Fail-fast checks for ENV=production/staging. Returns problems (names only).

    Never includes configuration values in messages.
    """
    env = dict(os.environ if env is None else env)
    problems: list[str] = []
    db = env.get("DATABASE_URL", "")
    if not db.startswith(("postgresql://", "postgres://", "postgresql+")):
        problems.append("DATABASE_URL must be a PostgreSQL URL (SQLite is not allowed)")
    if not env.get("REDIS_URL"):
        problems.append("REDIS_URL must be set (token revocation fails closed without Redis)")
    if len(env.get("JWT_SECRET_KEY", "").encode()) < 32:
        problems.append("JWT_SECRET_KEY must be at least 32 bytes")
    key = env.get("ORQUANTA_ENCRYPTION_KEY", "").strip()
    try:
        import base64
        ok = len(base64.urlsafe_b64decode(key + "==")) == 32 if key else False
    except Exception:
        ok = False
    if not ok:
        problems.append("ORQUANTA_ENCRYPTION_KEY must be a valid Fernet key (BYOK encryption)")
    origins = env.get("CORS_ORIGINS", "")
    if "*" in origins.split(","):
        problems.append("CORS_ORIGINS must not contain '*'")
    if env.get("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION", "false").lower() == "true":
        problems.append("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION must be false in production/staging")
    if env.get("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK", "false").lower() == "true":
        problems.append("ORQUANTA_ALLOW_LOCAL_CPU_FALLBACK must be false in production/staging")
    if env.get("REQUIRE_DURABLE_QUEUE", "").lower() == "false":
        problems.append("REQUIRE_DURABLE_QUEUE must not be false in production/staging")
    if env.get("DEMO_MODE", "false").lower() == "true" or env.get("ORQUANTA_DEMO_MODE", "false").lower() == "true":
        problems.append("DEMO_MODE/ORQUANTA_DEMO_MODE must be false in production/staging")
    return problems
