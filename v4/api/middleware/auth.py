"""
OrQuanta Agentic v1.0  -  JWT Authentication Middleware
"""

from __future__ import annotations

import os

from ...database.dsn import libpq_dsn as _libpq_dsn
import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, HTTPBearer, HTTPAuthorizationCredentials

logger = logging.getLogger("orquanta.auth")

# --- Redis access-token blacklist (lazy, fail-closed) ---
_redis_blacklist_client: Any = None
_redis_blacklist_failed_at: float | None = None
# After a failed connection attempt, requests fail closed for this many seconds
# before a reconnect is attempted. Bounded so a transient outage recovers
# without a restart, while an outage does not cause a connect storm.
_REDIS_RETRY_SECONDS = float(os.getenv("REDIS_AUTH_RETRY_SECONDS", "5"))


def _get_redis_blacklist() -> Any:
    """Lazy Redis client for access-token revocation checks.

    Returns the redis client, or the string "FAILED" if Redis is
    unavailable. Callers must treat "FAILED" as fail-closed: a token
    cannot be verified as non-revoked and must be rejected.
    """
    global _redis_blacklist_client, _redis_blacklist_failed_at
    import time as _time

    if _redis_blacklist_client == "FAILED":
        now = _time.monotonic()
        if _redis_blacklist_failed_at is None:
            _redis_blacklist_failed_at = now
        if now - _redis_blacklist_failed_at < _REDIS_RETRY_SECONDS:
            return "FAILED"
        _redis_blacklist_client = None  # retry window elapsed: reconnect below
    if _redis_blacklist_client is None:
        try:
            import redis as _redis_module

            _url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
            client = _redis_module.from_url(
                _url, decode_responses=True, socket_timeout=1.0, socket_connect_timeout=1.0
            )
            client.ping()
            _redis_blacklist_client = client
            _redis_blacklist_failed_at = None
        except Exception:
            _redis_blacklist_client = "FAILED"
            _redis_blacklist_failed_at = _time.monotonic()
            logger.error("Redis revocation store unavailable; authentication failing closed")
    return _redis_blacklist_client


_LOCAL_REVOKED_JTIS: dict[str, float] = {}


def _allow_local_in_memory_revocation() -> bool:
    """Explicit single-process offline dev fallback ONLY when opted-in outside prod/test."""
    env_name = (os.getenv("ENV") or os.getenv("ORQUANTA_ENV") or "production").lower()
    return (
        env_name in ("development", "dev", "local")
        and os.getenv("ORQUANTA_LOCAL_IN_MEMORY_REVOCATION", "false").lower() == "true"
    )


def revoke_access_token(payload: dict[str, Any]) -> None:
    """Blacklist an access token's jti until its natural expiry.

    Raises HTTPException 503 if the revocation store is unavailable, so callers
    never report a logout as successful when the token is still valid.
    """
    import time as _time

    jti = payload.get("jti")
    exp = int(payload.get("exp", 0))
    ttl = exp - int(_time.time())
    if not jti or ttl <= 0:
        return
    client = _get_redis_blacklist()
    try:
        if client == "FAILED":
            if _allow_local_in_memory_revocation():
                _LOCAL_REVOKED_JTIS[jti] = float(exp)
                return
            raise RuntimeError("revocation store unavailable")
        client.setex(f"blacklist:access:{jti}", ttl, "revoked")
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Token revocation is temporarily unavailable.",
        )


def _check_token_revoked(jti: str) -> None:
    """Raise HTTPException 401 if the token jti is revoked or Redis is unavailable.

    Fail-closed: if Redis cannot be reached, the token's revocation status
    cannot be established and the token is rejected (unless explicitly opted into
    single-process local dev revocation via ENV=development + ORQUANTA_LOCAL_IN_MEMORY_REVOCATION=true).
    """
    import time as _time

    _client = _get_redis_blacklist()
    if _client == "FAILED":
        if _allow_local_in_memory_revocation():
            now = _time.time()
            # Prune expired entries
            for k in [k for k, v in _LOCAL_REVOKED_JTIS.items() if v < now]:
                _LOCAL_REVOKED_JTIS.pop(k, None)
            if jti in _LOCAL_REVOKED_JTIS:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token has been revoked.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication service unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        blacklisted = _client.get(f"blacklist:access:{jti}")
    except Exception:
        # Redis operation failed (timeout, connection error, etc.) — fail closed.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication service unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if blacklisted:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )


# --- JWT configuration (single authoritative source) ---
_JWT_ENV = os.getenv("ENV", "production")
_JWT_SECRET_RAW = os.getenv("JWT_SECRET_KEY", "")

if not _JWT_SECRET_RAW:
    if _JWT_ENV == "production":
        raise RuntimeError(
            "FATAL: JWT_SECRET_KEY must be set in production. Refusing to start. "
            "Set JWT_SECRET_KEY in your environment variables."
        )
    # Development-only: ephemeral random secret, never a predictable hardcoded default.
    import secrets as _secrets_module

    _JWT_SECRET_RAW = _secrets_module.token_hex(32)
    logger.warning(
        "JWT_SECRET_KEY not set - using ephemeral dev secret (non-production mode only)"
    )

JWT_SECRET = _JWT_SECRET_RAW
JWT_ALGORITHMS = ["HS256"]
JWT_ALGORITHM = JWT_ALGORITHMS[0]
JWT_ACCESS_EXPIRE_MINUTES = int(os.getenv("JWT_ACCESS_EXPIRE_MINUTES", "15"))
# Backward-compatible: JWT_EXPIRE_HOURS still honored if explicitly set, but default is now 15 min.
_JWT_EXPIRE_HOURS_ENV = os.getenv("JWT_EXPIRE_HOURS")
if _JWT_EXPIRE_HOURS_ENV is not None:
    JWT_ACCESS_EXPIRE_MINUTES = int(_JWT_EXPIRE_HOURS_ENV) * 60
JWT_ISSUER = "orquanta-v4"
JWT_AUDIENCE = "orquanta-api"
JWT_TOKEN_VERSION = "2"
JWT_LEEWAY_SECONDS = 30

if _JWT_ENV == "production" and len(_JWT_SECRET_RAW.encode()) < 32:
    raise RuntimeError(
        "FATAL: JWT_SECRET_KEY must be at least 32 bytes (256 bits) for HS256 in production."
    )

http_bearer = HTTPBearer(auto_error=False)

# API-key scope model: "read" permits safe methods, "write" permits all methods,
# "admin" additionally satisfies require_admin for admin users.
API_KEY_READ_SCOPES = frozenset({"read", "write", "admin"})
API_KEY_WRITE_SCOPES = frozenset({"write", "admin"})


# ---------------------------------------------------------------------------
# Token utilities
# ---------------------------------------------------------------------------

def create_access_token(user_id: str, email: str, role: str = "user", org_id: str | None = None) -> str:
    """Create a signed JWT access token.

    Args:
        user_id: Unique user identifier.
        email: User email address.
        role: User role (user/admin).
        org_id: Optional organisation ID for tenant isolation.

    Returns:
        Signed JWT string.
    """
    expire = datetime.now(timezone.utc) + timedelta(minutes=JWT_ACCESS_EXPIRE_MINUTES)
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": user_id,
        "email": email,
        "role": role,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "jti": jti,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
        "ver": JWT_TOKEN_VERSION,
    }
    if org_id:
        payload["org_id"] = org_id
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT token.

    Args:
        token: JWT string.

    Returns:
        Decoded payload dict.

    Raises:
        HTTPException 401: If token is invalid or expired.

    Token contract (ver "2"), all enforced:
      * HS256 only (algorithm pinned; "none" and asymmetric algs rejected)
      * signature, exp, iat (and nbf when present) verified by PyJWT
      * iss == JWT_ISSUER and aud == JWT_AUDIENCE verified by PyJWT
      * sub, jti, exp, iat, iss, aud required; type == "access"; ver == "2"
      * jti not revoked (Redis, fail-closed)

    Migration: tokens issued before ver "2" (no iss/aud/jti/type) are rejected.
    Their maximum lifetime was 24 h, so the only effect of deploying this check
    is that holders of such tokens must sign in again. Other JWT types signed
    with the same key (password-reset, refresh) are rejected by the type check.
    """
    unauthorized = lambda detail: HTTPException(  # noqa: E731
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=JWT_ALGORITHMS,
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            leeway=JWT_LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise unauthorized("Token has expired. Please log in again.")
    except jwt.InvalidIssuerError:
        raise unauthorized("Invalid token: issuer mismatch.")
    except jwt.InvalidAudienceError:
        raise unauthorized("Invalid token: audience mismatch.")
    except jwt.InvalidTokenError:
        raise unauthorized("Invalid token.")

    if payload.get("type") != "access" or payload.get("ver") != JWT_TOKEN_VERSION:
        raise unauthorized("Invalid token.")
    if not isinstance(payload.get("sub"), str) or not payload["sub"]:
        raise unauthorized("Invalid token.")

    _check_token_revoked(payload["jti"])
    return payload


# ---------------------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------------------

def load_user_context(user: dict[str, Any]) -> dict[str, Any]:
    """Verify the token subject is an active user with an organisation and
    attach ``org_id``. Shared by HTTP and WebSocket authentication."""
    user_id = user.get("sub")
    # Enrich with org_id for organization-based tenant isolation
    try:
        conn = _get_db()
        ph = _ph()
        try:
            if _USE_PG:
                cur = conn.cursor()
                cur.execute(
                    f"SELECT organization_id, is_active FROM users WHERE id = {ph}",
                    (user_id,),
                )
                row = cur.fetchone()
                cur.close()
            else:
                row = conn.execute(
                    f"SELECT organization_id, is_active FROM users WHERE id = {ph}",
                    (user_id,),
                ).fetchone()
            if not row:
                logger.warning(f"JWT validation failed: user {user_id} not found in DB")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User no longer exists.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            # Check is_active - handle both boolean and integer (SQLite returns 0/1)
            is_active_val = row["is_active"]
            if is_active_val is False or is_active_val == 0:
                logger.warning(f"JWT validation failed: user {user_id} is inactive")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User account is disabled.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            org_id = row["organization_id"]
            if org_id is None:
                logger.warning(f"JWT validation failed: user {user_id} has no organisation")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User has not completed organisation onboarding.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            user["org_id"] = org_id
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"org_id lookup failed for user {user_id}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication service unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(http_bearer),
    request: Request = None,
) -> dict[str, Any]:
    """FastAPI dependency: extract and validate the current user.

    Supports two auth methods:
    1. Bearer JWT token (primary)
    2. Bearer sk-orq-... API key (programmatic access)

    Returns:
        User payload dict with sub, email, role.

    Raises:
        HTTPException 401: If no valid credentials provided.
    """
    # Method 1: Bearer token (JWT or sk-orq-... API key)
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
        if token.startswith("sk-orq-"):
            # User API key  -  look up in DB
            user = None
            try:
                from ..routers.api_keys import lookup_api_key
                user = lookup_api_key(token)
            except Exception as exc:
                logger.warning(f"API key lookup error: {type(exc).__name__}")
            if not user:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid or revoked API key.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            method = (request.method if request is not None else "GET").upper()
            needed = API_KEY_READ_SCOPES if method in ("GET", "HEAD", "OPTIONS") else API_KEY_WRITE_SCOPES
            if not set(user.get("scopes") or []) & needed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="API key scope does not permit this operation.",
                )
            return user
        user = decode_token(token)
        user_id = user.get("sub")
        if not user_id:
            logger.warning("JWT validation failed: token missing subject (sub) claim")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: missing user identity.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return load_user_context(user)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated. Provide a Bearer token.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_admin(user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """FastAPI dependency: require admin role."""
    if user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required for this operation.",
        )
    if user.get("auth_method") == "api_key" and "admin" not in (user.get("scopes") or []):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key scope 'admin' required for this operation.",
        )
    return user


def require_role(required_role: str):
    """Factory: return a dependency that requires the given role (or admin)."""

    async def _checker(user: dict = Depends(get_current_user)) -> dict[str, Any]:
        user_role = user.get("role")
        if user_role not in (required_role, "admin", "superadmin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{required_role}' required for this operation.",
            )
        return user

    return _checker


def require_scope(required_scope: str):
    """Factory: return a dependency that requires the given API key scope.

    JWT-authenticated users (no scopes claim) pass through; roles handle their
    authorization. API-key-authenticated users must have the required scope in
    their scopes list.
    """

    async def _checker(user: dict = Depends(get_current_user)) -> dict[str, Any]:
        if user.get("auth_method") == "api_key":
            # API key auth — enforce scope (an empty scope list grants nothing)
            if required_scope not in (user.get("scopes") or []):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"API key scope '{required_scope}' required for this operation.",
                )
        # JWT auth — no scopes claim; role-based authorization applies instead
        return user

    return _checker


# ---------------------------------------------------------------------------
# User store  -  PostgreSQL (prod) with SQLite fallback (local dev)
# ---------------------------------------------------------------------------

import hashlib
import sqlite3
import secrets as sec_module
from typing import Optional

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
        logger.info("Auth: PostgreSQL mode (DATABASE_URL detected)")
    except ImportError as exc:
        # Fail closed: a configured PostgreSQL deployment must never
        # silently fall back to SQLite.
        raise RuntimeError(
            "DATABASE_URL is configured for PostgreSQL but psycopg2-binary "
            "is not installed. Refusing to start to avoid silent SQLite fallback."
        ) from exc

_DB_FILE = os.getenv("ORQUANTA_SQLITE_PATH", "./orquanta_local.db") if not _USE_PG else None


def _get_db():
    """Return a database connection  -  PostgreSQL in prod, SQLite in dev."""
    if _USE_PG:
        # Import lazily: _USE_PG may be toggled at runtime (e.g. live PG tests)
        # after this module was imported in SQLite mode, so the module-level
        # import guard above may not have bound ``psycopg2``.
        import psycopg2
        import psycopg2.extras

        # connect_timeout=10 prevents startup hang on cross-region connections
        conn = psycopg2.connect(
            _libpq_dsn(_DATABASE_URL),
            cursor_factory=psycopg2.extras.RealDictCursor,
            connect_timeout=10,
        )
        conn.autocommit = False
        return conn
    else:
        conn = sqlite3.connect(_DB_FILE)
        conn.row_factory = sqlite3.Row
        return conn


def _ph() -> str:
    """Parameter placeholder  -  %s for PostgreSQL, ? for SQLite."""
    return "%s" if _USE_PG else "?"


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), iterations=100_000
    ).hex()


def make_password_hash(password: str) -> str:
    """Generate a salt and return combined salt:hash for storage."""
    salt = sec_module.token_hex(16)
    hashed = hash_password(password, salt)
    return f"{salt}:{hashed}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored salt:hash using constant-time comparison."""
    import hmac
    try:
        salt, hashed = stored_hash.split(":", 1)
        expected = hash_password(password, salt).encode()
        actual = hashed.encode()
        return hmac.compare_digest(expected, actual)
    except ValueError:
        return False


def _slugify(text: str) -> str:
    """Convert text to a URL-safe organisation slug."""
    import re
    slug = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')
    return slug or "org"


def register_user(email: str, password: str, name: str = "") -> dict[str, Any]:
    """Register a new user with their own organisation.

    Creates an Organisation and the User transactionally. The first user
    becomes the organisation owner. Never assigns users to a shared default
    organisation.
    """
    conn = _get_db()
    ph = _ph()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT id FROM users WHERE email = {ph}", (email.lower(),))
            existing = cur.fetchone()
        else:
            existing = conn.execute(
                f"SELECT id FROM users WHERE email = {ph}", (email.lower(),)
            ).fetchone()

        if existing:
            raise ValueError(f"Email '{email}' is already registered.")

        user_id = sec_module.token_hex(16)
        org_id = sec_module.token_hex(16)
        created_at = datetime.now(timezone.utc).isoformat()
        display_name = name or email.split("@")[0]
        password_hash = make_password_hash(password)

        # Derive organisation slug from email domain
        email_domain = email.lower().split("@")[-1] if "@" in email else "org"
        org_slug = _slugify(email_domain)
        org_name = name or f"{email_domain} Organisation"

        # Ensure slug uniqueness
        base_slug = org_slug
        counter = 1
        while True:
            if _USE_PG:
                cur.execute(f"SELECT id FROM organizations WHERE slug = {ph}", (org_slug,))
                slug_exists = cur.fetchone()
            else:
                slug_exists = conn.execute(
                    f"SELECT id FROM organizations WHERE slug = {ph}", (org_slug,)
                ).fetchone()
            if not slug_exists:
                break
            org_slug = f"{base_slug}-{counter}"
            counter += 1

        # Create organisation first
        org_sql = (
            f"INSERT INTO organizations (id, name, slug, plan, is_active, created_at, updated_at) "
            f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph})"
        )
        org_params = (org_id, org_name, org_slug, "starter", True, created_at, created_at)

        # Create user with organisation ownership - first user is the organisation owner
        user_sql = (
            f"INSERT INTO users (id, organization_id, email, name, hashed_password, role, is_active, created_at, updated_at, last_login_at) "
            f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})"
        )
        user_params = (user_id, org_id, email.lower(), display_name, password_hash, "owner", True, created_at, created_at, None)

        try:
            if _USE_PG:
                cur.execute(org_sql, org_params)
                cur.execute(user_sql, user_params)
                conn.commit()
                cur.close()
            else:
                conn.execute(org_sql, org_params)
                conn.execute(user_sql, user_params)
                conn.commit()
        except Exception:
            # Roll back both organisation and user on any failure
            if _USE_PG:
                conn.rollback()
                cur.close()
            else:
                conn.rollback()
            raise

        logger.info(f"User registered: {email} (id={user_id}, org={org_id})  -  {'PostgreSQL' if _USE_PG else 'SQLite'}")
        return {"id": user_id, "email": email.lower(), "name": display_name,
                "organization_id": org_id, "role": "owner", "created_at": created_at}
    finally:
        conn.close()


def authenticate_user(email: str, password: str) -> Optional[dict[str, Any]]:
    """Verify credentials and return a sanitized user principal.

    Never returns hashed_password, salt, or any credential material to callers.
    Internal authentication may access the hash, but public callers receive
    only safe principal fields.
    """
    conn = _get_db()
    ph = _ph()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT * FROM users WHERE email = {ph}", (email.lower(),))
            row = cur.fetchone()
            cur.close()
            if row is None:
                return None
            row = dict(row)
        else:
            row = conn.execute(
                f"SELECT * FROM users WHERE email = {ph}", (email.lower(),)
            ).fetchone()
            if row is None:
                return None
            row = dict(row)

        if verify_password(password, row["hashed_password"]):
            # Strip credential material before returning to callers
            row.pop("hashed_password", None)
            row.pop("salt", None)
            row.pop("hashed_pw", None)
            return row
        return None
    finally:
        conn.close()


def record_last_login(user_id: str) -> None:
    """Best-effort update of users.last_login_at upon successful login."""
    if not user_id:
        return
    conn = _get_db()
    ph = _ph()
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        sql = f"UPDATE users SET last_login_at = {ph}, updated_at = {ph} WHERE id = {ph}"
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(sql, (now_iso, now_iso, user_id))
            conn.commit()
            cur.close()
        else:
            conn.execute(sql, (now_iso, now_iso, user_id))
            conn.commit()
    except Exception:
        pass
    finally:
        conn.close()

