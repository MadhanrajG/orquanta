"""
OrQuanta Agentic v1.0 — Security Headers Middleware + Auth Hardening

Implements:
  - HTTPS enforcement (redirect HTTP → HTTPS)
  - Security response headers (HSTS, CSP, X-Frame-Options, etc.)
  - CORS strict policy with allowlist
  - API key hashing (SHA-256 + salt, never stored plaintext)
  - JWT refresh token rotation with Redis blacklist
  - Request ID injection for log correlation
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from typing import Any

# Single authoritative JWT secret source from auth middleware (no hardcoded fallbacks).
from ..api.middleware.auth import (  # noqa: E402
    JWT_SECRET as SECURITY_JWT_SECRET,
    JWT_ALGORITHM as SECURITY_JWT_ALGORITHM,
    JWT_ACCESS_EXPIRE_MINUTES as SECURITY_JWT_ACCESS_EXPIRE_MINUTES,
)

logger = logging.getLogger("orquanta.security.headers")

HTTPS_ENFORCE = os.getenv("HTTPS_ENFORCE", "false").lower() == "true"
JWT_SECRET_KEY = SECURITY_JWT_SECRET
JWT_ALGORITHM = SECURITY_JWT_ALGORITHM
JWT_ACCESS_EXPIRE_MINUTES = SECURITY_JWT_ACCESS_EXPIRE_MINUTES
JWT_REFRESH_EXPIRE_DAYS = int(os.getenv("JWT_REFRESH_EXPIRE_DAYS", "30"))
API_KEY_SALT = os.getenv("API_KEY_SALT")
if not API_KEY_SALT:
    _env = os.getenv("ENV", "production").lower()
    _demo = os.getenv("ORQUANTA_DEMO_MODE", "false").lower() in ("true", "1")
    if _env not in ("test", "development", "dev") and not _demo:
        raise RuntimeError(
            "FATAL: API_KEY_SALT must be set in production. "
            "Generate a strong random value (e.g. openssl rand -hex 32) and set "
            "API_KEY_SALT in your environment. Existing API key hashes were created "
            "with the previous salt and will NOT verify after rotation — reissue all "
            "API keys after changing this value."
        )
    # Ephemeral salt for non-production: keys won't persist across restarts,
    # which is acceptable for dev/test. Warn loudly.
    API_KEY_SALT = secrets.token_hex(32)
    logger.warning(
        "API_KEY_SALT not set — using ephemeral random salt. API key hashes will "
        "NOT persist across restarts. Set API_KEY_SALT explicitly in production."
    )
ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv(
        "CORS_ORIGINS",
        "https://orquanta.com,https://www.orquanta.com,"
        "https://orquanta-app.pages.dev"
    ).split(",") if o.strip()
]


# ─── Security Headers Middleware ─────────────────────────────────────────────

def make_security_headers_middleware():
    """Create starlette middleware that adds all security headers."""
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import RedirectResponse

    class SecurityHeadersMiddleware(BaseHTTPMiddleware):
        _CSP = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob: https://fastapi.tiangolo.com; "
            "connect-src 'self' ws: wss: https://orquanta.com https://www.orquanta.com; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )

        async def dispatch(self, request, call_next):
            # 1. HTTPS redirect
            if HTTPS_ENFORCE and request.url.scheme == "http":
                https_url = request.url.replace(scheme="https")
                return RedirectResponse(url=str(https_url), status_code=301)

            # 2. Inject request ID for log correlation
            request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
            request.state.request_id = request_id

            response = await call_next(request)

            # 3. Add security headers
            response.headers.update({
                "X-Request-ID": request_id,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "X-XSS-Protection": "1; mode=block",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Permissions-Policy": (
                    "camera=(), microphone=(), geolocation=(), "
                    "payment=(), usb=(), interest-cohort=()"
                ),
                "Content-Security-Policy": self._CSP,
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
            })

            # HSTS only over HTTPS
            if request.url.scheme == "https":
                response.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains; preload"
                )

            # Remove server identity headers
            response.headers.pop("Server", None)
            response.headers.pop("X-Powered-By", None)

            return response

    return SecurityHeadersMiddleware


# ─── CORS configuration ───────────────────────────────────────────────────────

def get_cors_config() -> dict[str, Any]:
    """Return strict CORS configuration for FastAPI."""
    return {
        "allow_origins": ALLOWED_ORIGINS,
        "allow_credentials": True,
        "allow_methods": ["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        "allow_headers": [
            "Authorization", "Content-Type", "X-Request-ID",
            "X-API-Key", "Accept", "Origin",
        ],
        "expose_headers": [
            "X-Request-ID", "X-RateLimit-Remaining",
            "X-RateLimit-Reset", "X-RateLimit-Limit",
        ],
        "max_age": 600,
    }


# ─── API Key management ───────────────────────────────────────────────────────

class APIKeyManager:
    """
    Secure API key generation and verification.

    Keys are NEVER stored in plaintext. We store:
      - key_prefix (first 8 chars, for fast lookup)
      - key_hash   (SHA-256 HMAC with fixed salt)

    Key format: bm_v4_{random_32_hex}
    """

    KEY_PREFIX_LEN = 8
    KEY_PREFIX_FORMAT = "bm_v4_"

    @classmethod
    def generate(cls) -> tuple[str, str, str]:
        """
        Generate a new API key.
        Returns: (full_key, key_prefix, key_hash)

        full_key is returned ONCE — never stored.
        key_prefix and key_hash are stored in DB.
        """
        random_part = secrets.token_hex(32)
        full_key = f"{cls.KEY_PREFIX_FORMAT}{random_part}"
        prefix = full_key[:cls.KEY_PREFIX_LEN + 6]   # "bm_v4_" + 8 chars
        key_hash = cls.hash_key(full_key)
        return full_key, prefix, key_hash

    @classmethod
    def hash_key(cls, full_key: str) -> str:
        """Produce a deterministic HMAC-SHA256 hash of a key."""
        return hmac.new(
            API_KEY_SALT.encode(),
            full_key.encode(),
            hashlib.sha256
        ).hexdigest()

    @classmethod
    def verify(cls, provided_key: str, stored_hash: str) -> bool:
        """Constant-time comparison — safe against timing attacks."""
        expected_hash = cls.hash_key(provided_key)
        return hmac.compare_digest(expected_hash, stored_hash)

    @classmethod
    def extract_prefix(cls, key: str) -> str | None:
        """Extract the prefix for database lookup."""
        if not key.startswith(cls.KEY_PREFIX_FORMAT):
            return None
        return key[:cls.KEY_PREFIX_LEN + 6]


# ─── JWT Token management ─────────────────────────────────────────────────────

class JWTManager:
    """
    Secure JWT access + refresh token pair.

    Delegates access-token issuance/verification to the canonical
    implementation in ``v4.api.middleware.auth`` (single pyjwt source of truth).
    Refresh-token rotation, revocation write-path, and session invalidation
    remain here but now use pyjwt instead of python-jose.

    Refresh tokens are tracked in Redis for:
      - Rotation: old refresh token → new pair
      - Revocation: logout invalidates all sessions
      - Hijacking detection: reuse of old token = forced logout
    """

    def __init__(self) -> None:
        self._redis = None
        self._connect_redis()

    def _connect_redis(self) -> None:
        try:
            import redis
            url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
            self._redis = redis.from_url(url, decode_responses=True, socket_timeout=1.0)
            self._redis.ping()
        except Exception:
            self._redis = None

    def create_access_token(self, user_id: str, email: str, role: str, org_id: str = "") -> str:
        """Create a short-lived access JWT (delegates to auth.py canonical)."""
        from ..api.middleware.auth import create_access_token
        return create_access_token(user_id, email, role, org_id or None)

    def create_refresh_token(self, user_id: str) -> str:
        """Create a long-lived refresh JWT and register in Redis."""
        import jwt as _jwt
        now = int(time.time())
        jti = secrets.token_hex(32)
        payload = {
            "sub": user_id,
            "iat": now,
            "exp": now + (JWT_REFRESH_EXPIRE_DAYS * 86400),
            "jti": jti,
            "type": "refresh",
        }
        token = _jwt.encode(payload, SECURITY_JWT_SECRET, algorithm=SECURITY_JWT_ALGORITHM)

        # Register in Redis
        if self._redis:
            key = f"refresh_token:{user_id}:{jti}"
            self._redis.setex(key, JWT_REFRESH_EXPIRE_DAYS * 86400, "active")

        return token

    def verify_access_token(self, token: str) -> dict[str, Any] | None:
        """Verify and decode an access JWT. Returns payload or None.

        Fail-closed: delegates to auth.decode_token (pyjwt, canonical), then
        enforces Redis revocation check — a token with a jti is rejected when
        Redis is unavailable or the token is blacklisted.
        """
        from ..api.middleware.auth import decode_token, _check_token_revoked
        try:
            payload = decode_token(token)
        except Exception:
            return None
        if payload.get("type") != "access":
            return None
        jti = payload.get("jti", "")
        if jti:
            # Fail-closed: raises HTTPException if Redis unavailable or revoked.
            _check_token_revoked(jti)
        return payload

    def rotate_refresh_token(self, old_refresh_token: str) -> tuple[str, str] | None:
        """
        Exchange an old refresh token for a new access+refresh pair.
        Old token is invalidated — reuse triggers forced logout.
        Returns (new_access_token, new_refresh_token) or None if invalid.
        """
        import jwt as _jwt
        try:
            payload = _jwt.decode(old_refresh_token, SECURITY_JWT_SECRET, algorithms=[SECURITY_JWT_ALGORITHM])
            if payload.get("type") != "refresh":
                return None

            user_id = payload["sub"]
            jti = payload["jti"]

            if self._redis is None:
                # Redis unavailable — fail closed: cannot verify refresh token
                # is still active or prevent reuse.
                logger.warning("[JWTManager] rotate_refresh_token: Redis unavailable, rejecting rotation")
                return None
            redis_key = f"refresh_token:{user_id}:{jti}"
            if not self._redis.get(redis_key):
                # Token already used — detect hijacking
                self._revoke_all_sessions(user_id)
                logger.warning(f"[JWTManager] REFRESH TOKEN REUSE DETECTED — user {user_id} forced logout")
                return None
            # Invalidate old token
            self._redis.delete(redis_key)

            # Issue new pair
            new_access = self.create_access_token(user_id, payload.get("email", ""), payload.get("role", "operator"))
            new_refresh = self.create_refresh_token(user_id)
            return new_access, new_refresh

        except Exception:
            return None

    def revoke_token(self, token: str) -> None:
        """Blacklist an access token until its natural expiry."""
        import jwt as _jwt
        try:
            from ..api.middleware.auth import JWT_AUDIENCE, JWT_ISSUER
            payload = _jwt.decode(
                token, SECURITY_JWT_SECRET, algorithms=[SECURITY_JWT_ALGORITHM],
                audience=JWT_AUDIENCE, issuer=JWT_ISSUER,
            )
        except Exception:
            logger.warning("[JWTManager] revoke_token: invalid token, cannot blacklist")
            return
        jti = payload.get("jti", "")
        if not jti:
            logger.warning("[JWTManager] revoke_token: token missing jti, cannot blacklist")
            return
        ttl = payload.get("exp", 0) - int(time.time())
        if ttl <= 0:
            return  # Token already expired, no need to blacklist
        if self._redis is None:
            logger.warning("[JWTManager] revoke_token: Redis unavailable, cannot blacklist token")
            return
        self._redis.setex(f"blacklist:access:{jti}", ttl, "revoked")

    def _revoke_all_sessions(self, user_id: str) -> None:
        """Nuclear option: delete all refresh tokens for a user."""
        if self._redis:
            for key in self._redis.scan_iter(f"refresh_token:{user_id}:*"):
                self._redis.delete(key)


# ─── Singletons ───────────────────────────────────────────────────────────────

_jwt_manager: JWTManager | None = None

def get_jwt_manager() -> JWTManager:
    global _jwt_manager
    if _jwt_manager is None:
        _jwt_manager = JWTManager()
    return _jwt_manager
