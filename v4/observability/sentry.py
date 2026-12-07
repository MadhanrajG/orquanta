"""
OrQuanta  -  Sentry error reporting (optional, fail-safe)
=========================================================
Initialises Sentry when SENTRY_DSN is configured. Never raises: telemetry must
not be able to take down the API. Sensitive request data is scrubbed.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("orquanta.sentry")

_initialized = False


def init_sentry() -> bool:
    """Initialise Sentry if SENTRY_DSN is set. Returns True if enabled."""
    global _initialized
    if _initialized:
        return True
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        logger.info("[Sentry] SENTRY_DSN not set — error reporting disabled")
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration

        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("ENV", "production"),
            release=os.getenv("SENTRY_RELEASE", "orquanta-2.0"),
            traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
            send_default_pii=False,
            integrations=[StarletteIntegration(), FastApiIntegration()],
        )
        _initialized = True
        logger.info("[Sentry] error reporting enabled")
        return True
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(f"[Sentry] init failed (non-fatal): {exc}")
        return False