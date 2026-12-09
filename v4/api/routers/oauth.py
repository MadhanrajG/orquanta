"""
OrQuanta  -  Google + GitHub OAuth2 Routes

/auth/google/login    -> redirect to Google consent screen
/auth/google/callback -> exchange code, create/find user -> redirect /app?oauth_code=<one-time code>
POST /auth/oauth/exchange -> SPA swaps the one-time code (+ binding cookie) for the JWT.
The JWT never appears in a URL, CDN/access log or Referer header.
/auth/github/login    -> redirect to GitHub consent screen
/auth/github/callback -> same

No authlib required  -  uses httpx (already in requirements).
State parameter is HMAC-signed to prevent CSRF.

Required env vars (optional  -  routes return 302 to /app?error=not_configured if absent):
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
  GITHUB_CLIENT_ID,  GITHUB_CLIENT_SECRET
  APP_URL (default: https://orquanta.com)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

logger = logging.getLogger("orquanta.oauth")

router = APIRouter(prefix="/auth", tags=["auth"])

# Single authoritative JWT secret source from auth middleware (no hardcoded fallbacks).
from ..middleware.auth import JWT_SECRET as _JWT_SECRET  # noqa: E402

_APP_URL = os.getenv("APP_URL", "https://orquanta.com")

_GOOGLE_CLIENT_ID     = os.getenv("GOOGLE_CLIENT_ID", "")
_GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
_GOOGLE_AUTH_URL      = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN_URL     = "https://oauth2.googleapis.com/token"
_GOOGLE_USERINFO_URL  = "https://www.googleapis.com/oauth2/v3/userinfo"

_GITHUB_CLIENT_ID     = os.getenv("GITHUB_CLIENT_ID", "")
_GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")
_GITHUB_AUTH_URL      = "https://github.com/login/oauth/authorize"
_GITHUB_TOKEN_URL     = "https://github.com/login/oauth/access_token"
_GITHUB_USER_URL      = "https://api.github.com/user"
_GITHUB_EMAILS_URL    = "https://api.github.com/user/emails"


# --- Optional Redis-backed state store --------------------------------------
# Falls back to in-process dicts when Redis is unavailable. In-process stores
# only work with a single API instance; Redis enables horizontal scaling.
_REDIS_URL = os.getenv("REDIS_URL", "")
_redis_client = None

_redis_failed_at: float | None = None
_REDIS_RETRY_COOLDOWN_S = 30.0


def _get_redis():
    """Lazily connect to Redis (re-evaluates after cooldown); returns None if unavailable."""
    global _redis_client, _redis_failed_at
    if _redis_client is False:
        return None
    if _redis_client is not None:
        return _redis_client
    redis_url = os.getenv("REDIS_URL", "") or _REDIS_URL
    if not redis_url:
        return None
    if _redis_failed_at is not None and (time.time() - _redis_failed_at) < _REDIS_RETRY_COOLDOWN_S:
        return None
    try:
        import redis as _redis_mod

        client = _redis_mod.from_url(redis_url, decode_responses=True, socket_timeout=1.0)
        client.ping()
        _redis_client = client
        _redis_failed_at = None
    except Exception:
        _redis_failed_at = time.time()
        return None
    return _redis_client


def _redis_prefix(key: str) -> str:
    return f"oauth:{key}"


# --- CSRF state + one-time handoff -------------------------------------------
# Login CSRF defence: the signed state embeds a nonce that must equal the
# HttpOnly cookie set on *this* browser at /login, and each state is single-use.
# Token handoff: the callback stores the JWT under a random one-time code bound
# to a second HttpOnly cookie; the SPA exchanges it via POST within 60 s.
# Redis-backed when available (multi-instance); in-process fallback otherwise.
_STATE_COOKIE = "oq_oauth_state"
_HANDOFF_COOKIE = "oq_oauth_handoff"
_STATE_TTL = 300
_HANDOFF_TTL = 60
_COOKIE_SECURE = _APP_URL.startswith("https://")
_used_states: dict[str, float] = {}
_handoffs: dict[str, tuple[str, str, float]] = {}   # code -> (jwt, binding, expiry)


def _prune_fallback_dicts(now: float) -> None:
    if len(_used_states) > 200:
        for k in [k for k, exp in list(_used_states.items()) if exp < now]:
            _used_states.pop(k, None)
    if len(_handoffs) > 200:
        for k in [k for k, v in list(_handoffs.items()) if v[2] < now]:
            _handoffs.pop(k, None)


def _state_used(nonce: str) -> bool:
    """Check-and-mark a state nonce as single-use. Returns True if already used."""
    r = _get_redis()
    if r:
        key = _redis_prefix(f"state:{nonce}")
        # SET NX EX — atomically mark single-use with TTL
        result = r.set(key, "1", nx=True, ex=_STATE_TTL)
        return result is None  # None = key already existed (already used)
    now = time.time()
    _prune_fallback_dicts(now)
    exp = _used_states.get(nonce)
    if exp is not None and exp >= now:
        return True
    _used_states[nonce] = now + _STATE_TTL
    return False


def _state_get(nonce: str) -> Optional[float]:
    """Get state nonce expiry (Redis) or from in-process store."""
    r = _get_redis()
    if r:
        ttl = r.ttl(_redis_prefix(f"state:{nonce}"))
        return ttl if ttl > 0 else None
    return _used_states.get(nonce)


def _handoff_store(code: str, jwt: str, binding: str, ttl: int) -> None:
    """Store a handoff code (Redis or in-process)."""
    r = _get_redis()
    if r:
        r.setex(_redis_prefix(f"handoff:{code}"), ttl, json.dumps({"jwt": jwt, "binding": binding}))
    else:
        now = time.time()
        _prune_fallback_dicts(now)
        _handoffs[code] = (jwt, binding, now + ttl)


def _handoff_get_and_delete(code: str) -> Optional[tuple[str, str]]:
    """Atomically get and delete a handoff code. Returns (jwt, binding) or None."""
    r = _get_redis()
    if r:
        key = _redis_prefix(f"handoff:{code}")
        val = r.getdel(key)
        if val:
            data = json.loads(val)
            return data["jwt"], data["binding"]
        return None
    entry = _handoffs.pop(code, None)
    if entry:
        if entry[2] < time.time():
            return None
        return entry[0], entry[1]
    return None


def _make_state(provider: str, nonce: str) -> str:
    data = json.dumps({"p": provider, "ts": int(time.time()), "n": nonce})
    sig = hmac.new(_JWT_SECRET.encode(), data.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{data}|{sig}".encode()).decode()


def _verify_state(state: str, provider: str, cookie_nonce: str | None) -> bool:
    try:
        decoded = base64.urlsafe_b64decode(state.encode()).decode()
        data_str, sig = decoded.rsplit("|", 1)
        expected = hmac.new(_JWT_SECRET.encode(), data_str.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return False
        data = json.loads(data_str)
        nonce = str(data.get("n", ""))
        now = time.time()
        if (data.get("p") != provider or not (0 <= now - data.get("ts", 0) < _STATE_TTL)
                or not cookie_nonce or not hmac.compare_digest(nonce, cookie_nonce)
                or _state_used(nonce)):
            return False
        return True
    except Exception:
        return False


def _login_redirect(url: str, nonce: str) -> RedirectResponse:
    resp = RedirectResponse(url=url, status_code=302)
    resp.set_cookie(_STATE_COOKIE, nonce, max_age=_STATE_TTL, httponly=True,
                    secure=_COOKIE_SECURE, samesite="lax", path="/auth")
    return resp


def _success_redirect(token: str) -> RedirectResponse:
    code = secrets.token_urlsafe(32)
    binding = secrets.token_urlsafe(32)
    _handoff_store(code, token, binding, _HANDOFF_TTL)
    resp = RedirectResponse(url=f"{_APP_URL}/app?oauth_code={code}", status_code=302)
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.set_cookie(_HANDOFF_COOKIE, binding, max_age=_HANDOFF_TTL, httponly=True,
                    secure=_COOKIE_SECURE, samesite="strict", path="/auth")
    resp.delete_cookie(_STATE_COOKIE, path="/auth")
    return resp


def _err(msg: str) -> RedirectResponse:
    resp = RedirectResponse(url=f"{_APP_URL}/app?error={msg}", status_code=302)
    resp.delete_cookie(_STATE_COOKIE, path="/auth")
    return resp


class _ExchangeRequest(BaseModel):
    code: str


@router.post("/oauth/exchange", include_in_schema=False)
async def oauth_exchange(body: _ExchangeRequest, request: Request):
    """Swap a one-time OAuth handoff code for the access token (single use)."""
    entry = _handoff_get_and_delete(body.code)
    binding = request.cookies.get(_HANDOFF_COOKIE, "")
    if not entry or not binding or not hmac.compare_digest(entry[1], binding):
        raise HTTPException(status_code=400, detail="Invalid or expired sign-in code.")
    return {"access_token": entry[0], "token_type": "bearer"}


# --- Google --------------------------------------------------------------------

@router.get("/google/login", include_in_schema=False)
async def google_login():
    """Redirect user to Google consent screen."""
    if not _GOOGLE_CLIENT_ID:
        return _err("google_not_configured")
    nonce = secrets.token_urlsafe(24)
    state = _make_state("google", nonce)
    cb = f"{_APP_URL}/auth/google/callback"
    url = (
        f"{_GOOGLE_AUTH_URL}?client_id={_GOOGLE_CLIENT_ID}"
        f"&redirect_uri={cb}&response_type=code"
        f"&scope=openid+email+profile&state={state}&access_type=offline"
    )
    return _login_redirect(url, nonce)


@router.get("/google/callback", include_in_schema=False)
async def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Exchange Google auth code for JWT and redirect to app."""
    if error or not code:
        return _err(error or "google_auth_failed")
    if not _verify_state(state, "google", request.cookies.get(_STATE_COOKIE)):
        return _err("invalid_state")

    cb = f"{_APP_URL}/auth/google/callback"
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            tr = await c.post(_GOOGLE_TOKEN_URL, data={
                "code": code, "client_id": _GOOGLE_CLIENT_ID,
                "client_secret": _GOOGLE_CLIENT_SECRET,
                "redirect_uri": cb, "grant_type": "authorization_code",
            })
            if tr.status_code != 200:
                logger.warning(f"[OAuth/Google] token exchange failed: {tr.text[:200]}")
                return _err("google_token_failed")
            access_token = tr.json().get("access_token", "")

            ur = await c.get(_GOOGLE_USERINFO_URL,
                             headers={"Authorization": f"Bearer {access_token}"})
            if ur.status_code != 200:
                return _err("google_userinfo_failed")
            info = ur.json()
    except Exception as exc:
        logger.error(f"[OAuth/Google] HTTP error: {exc}")
        return _err("google_http_error")

    email = info.get("email", "")
    if not email:
        return _err("google_no_email")

    try:
        token = _get_or_create_oauth_user(email, info.get("name", ""), "google")
        logger.info(f"[OAuth/Google] Login: {email}")
        return _success_redirect(token)
    except PermissionError:
        return _err("account_disabled")
    except Exception as exc:
        logger.error(f"[OAuth/Google] user create failed: {exc}")
        return _err("user_create_failed")


# --- GitHub --------------------------------------------------------------------

@router.get("/github/login", include_in_schema=False)
async def github_login():
    """Redirect user to GitHub consent screen."""
    if not _GITHUB_CLIENT_ID:
        return _err("github_not_configured")
    nonce = secrets.token_urlsafe(24)
    state = _make_state("github", nonce)
    cb = f"{_APP_URL}/auth/github/callback"
    url = (
        f"{_GITHUB_AUTH_URL}?client_id={_GITHUB_CLIENT_ID}"
        f"&redirect_uri={cb}&scope=user:email&state={state}"
    )
    return _login_redirect(url, nonce)


@router.get("/github/callback", include_in_schema=False)
async def github_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Exchange GitHub auth code for JWT and redirect to app."""
    if error or not code:
        return _err(error or "github_auth_failed")
    if not _verify_state(state, "github", request.cookies.get(_STATE_COOKIE)):
        return _err("invalid_state")

    cb = f"{_APP_URL}/auth/github/callback"
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            tr = await c.post(_GITHUB_TOKEN_URL, data={
                "code": code, "client_id": _GITHUB_CLIENT_ID,
                "client_secret": _GITHUB_CLIENT_SECRET,
                "redirect_uri": cb,
            }, headers={"Accept": "application/json"})
            if tr.status_code != 200:
                return _err("github_token_failed")
            access_token = tr.json().get("access_token", "")
            if not access_token:
                return _err("github_token_empty")

            gh_headers = {
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            pr = await c.get(_GITHUB_USER_URL, headers=gh_headers)
            if pr.status_code != 200:
                return _err("github_profile_failed")
            profile = pr.json()

            # Fetch primary verified email if not public
            email = profile.get("email", "")
            if not email:
                er = await c.get(_GITHUB_EMAILS_URL, headers=gh_headers)
                if er.status_code == 200:
                    for e in er.json():
                        if isinstance(e, dict) and e.get("primary") and e.get("verified"):
                            email = e["email"]
                            break
    except Exception as exc:
        logger.error(f"[OAuth/GitHub] HTTP error: {exc}")
        return _err("github_http_error")

    if not email:
        return _err("github_no_email")

    try:
        name = profile.get("name", "") or profile.get("login", "")
        token = _get_or_create_oauth_user(email, name, "github")
        logger.info(f"[OAuth/GitHub] Login: {email}")
        return _success_redirect(token)
    except PermissionError:
        return _err("account_disabled")
    except Exception as exc:
        logger.error(f"[OAuth/GitHub] user create failed: {exc}")
        return _err("user_create_failed")


# --- Shared helper -------------------------------------------------------------

def _get_or_create_oauth_user(email: str, name: str, provider: str) -> str:
    """Find existing user or create new one; return signed JWT."""
    from ..middleware.auth import (
        _get_db, _USE_PG, _ph, create_access_token, register_user,
    )
    email = email.strip().lower()
    ph = _ph()

    # Look up existing user
    conn = _get_db()
    try:
        if _USE_PG:
            cur = conn.cursor()
            cur.execute(f"SELECT id, role, organization_id, is_active FROM users WHERE email = {ph}", (email,))
            row = cur.fetchone()
            cur.close()
        else:
            row = conn.execute(
                f"SELECT id, role, organization_id, is_active FROM users WHERE email = {ph}", (email,)
            ).fetchone()
    except Exception:
        row = None
    finally:
        conn.close()

    if row:
        row = dict(row)
        is_active = row.get("is_active", True)
        if is_active is False or is_active == 0:
            raise PermissionError("Account is disabled.")
        return create_access_token(
            user_id=row["id"],
            email=email,
            role=row.get("role", "owner"),
            org_id=row.get("organization_id"),
        )

    # New user  -  assign a random unguessable password (OAuth users never need it)
    user = register_user(
        email=email,
        password=secrets.token_urlsafe(32),
        name=name or email.split("@")[0],
    )
    logger.info(f"[OAuth/{provider}] Created new user: {email}")
    return create_access_token(
        user_id=user["id"],
        email=email,
        role=user.get("role", "owner"),
        org_id=user.get("organization_id"),
    )
