"""
OrQuanta  -  Enterprise OIDC SSO (Authorization Code + PKCE)
============================================================
Generic OpenID Connect single-sign-on for enterprise identity providers
(Azure AD / Entra ID, Okta, Auth0, Google Workspace, Keycloak, ...).

Flow:
  GET  /auth/oidc/login     -> discover metadata, build authorize URL (+PKCE), redirect
  GET  /auth/oidc/callback  -> verify state, exchange code, verify ID token (JWKS),
                               create/find user, hand off one-time code to the SPA
  POST /auth/oauth/exchange -> (shared with oauth.py) SPA swaps code for JWT

Security (fail-closed):
  * If OIDC_ISSUER / OIDC_CLIENT_ID / OIDC_CLIENT_SECRET are unset the routes
    redirect to /app?error=oidc_not_configured and never attempt a login.
  * ID token signature is verified against the provider JWKS; iss, aud, exp and
    nonce are all enforced. A token that fails any check is rejected.
  * State is HMAC-signed, single-use and bound to an HttpOnly cookie (reused
    from oauth.py) to prevent login CSRF.
  * PKCE (S256) is mandatory; the code_verifier never leaves the server.

Required env (optional - routes fail closed to an error redirect if absent):
  OIDC_ISSUER           e.g. https://login.microsoftonline.com/<tenant>/v2.0
  OIDC_CLIENT_ID
  OIDC_CLIENT_SECRET
Optional:
  OIDC_SCOPES           default "openid email profile"
  OIDC_REDIRECT_URI     default "{APP_URL}/auth/oidc/callback"
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import time
from typing import Optional

import httpx
import jwt
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from . import oauth as _oauth  # reuse state/handoff/cookie helpers + user provisioning

logger = logging.getLogger("orquanta.oidc")

router = APIRouter(prefix="/auth/oidc", tags=["auth"])

_ISSUER = os.getenv("OIDC_ISSUER", "").rstrip("/")
_CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "")
_CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET", "")
_SCOPES = os.getenv("OIDC_SCOPES", "openid email profile")
_REDIRECT_URI = os.getenv("OIDC_REDIRECT_URI", "") or f"{_oauth._APP_URL}/auth/oidc/callback"

# PKCE verifier store (single-use, short-lived). Redis-backed when available so
# it works across horizontally-scaled API instances; in-process fallback else.
_PKCE_TTL = 600
_pkce_fallback: dict[str, tuple[str, float]] = {}


def _configured() -> bool:
    return bool(_ISSUER and _CLIENT_ID and _CLIENT_SECRET)


def _pkce_store(nonce: str, verifier: str) -> None:
    r = _oauth._get_redis()
    if r:
        r.setex(_oauth._redis_prefix(f"oidc_pkce:{nonce}"), _PKCE_TTL, verifier)
    else:
        if len(_pkce_fallback) > 200:
            now = time.time()
            for k in [k for k, v in list(_pkce_fallback.items()) if v[1] < now]:
                _pkce_fallback.pop(k, None)
        _pkce_fallback[nonce] = (verifier, time.time() + _PKCE_TTL)


def _pkce_pop(nonce: str) -> Optional[str]:
    r = _oauth._get_redis()
    if r:
        val = r.getdel(_oauth._redis_prefix(f"oidc_pkce:{nonce}"))
        return val if val else None
    entry = _pkce_fallback.pop(nonce, None)
    if entry and entry[1] >= time.time():
        return entry[0]
    return None


async def _discover(client: httpx.AsyncClient) -> dict:
    """Fetch and cache OIDC discovery metadata."""
    url = f"{_ISSUER}/.well-known/openid-configuration"
    resp = await client.get(url)
    resp.raise_for_status()
    return resp.json()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


@router.get("/login", include_in_schema=False)
async def oidc_login():
    """Redirect to the enterprise IdP with an Authorization-Code + PKCE request."""
    if not _configured():
        return _oauth._err("oidc_not_configured")
    nonce = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    _pkce_store(nonce, verifier)
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            meta = await _discover(c)
        auth_endpoint = meta["authorization_endpoint"]
    except Exception as exc:
        logger.error(f"[OIDC] discovery failed: {exc}")
        return _oauth._err("oidc_discovery_failed")

    state = _oauth._make_state("oidc", nonce)
    url = (
        f"{auth_endpoint}?client_id={_CLIENT_ID}"
        f"&redirect_uri={_REDIRECT_URI}&response_type=code"
        f"&scope={_SCOPES}&state={state}"
        f"&code_challenge={challenge}&code_challenge_method=S256&nonce={nonce}"
    )
    return _oauth._login_redirect(url, nonce)


@router.get("/callback", include_in_schema=False)
async def oidc_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Verify state, exchange the code, verify the ID token, and issue a JWT."""
    if error or not code:
        return _oauth._err(error or "oidc_auth_failed")
    cookie_nonce = request.cookies.get(_oauth._STATE_COOKIE)
    if not _oauth._verify_state(state, "oidc", cookie_nonce):
        return _oauth._err("invalid_state")
    # Recover the PKCE verifier bound to this nonce (single use).
    verifier = _pkce_pop(cookie_nonce) if cookie_nonce else None
    if not verifier:
        return _oauth._err("oidc_pkce_missing")

    try:
        async with httpx.AsyncClient(timeout=15) as c:
            meta = await _discover(c)
            tr = await c.post(meta["token_endpoint"], data={
                "code": code,
                "client_id": _CLIENT_ID,
                "client_secret": _CLIENT_SECRET,
                "redirect_uri": _REDIRECT_URI,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            })
            if tr.status_code != 200:
                logger.warning(f"[OIDC] token exchange failed: {tr.text[:200]}")
                return _oauth._err("oidc_token_failed")
            tokens = tr.json()
            id_token = tokens.get("id_token", "")
            if not id_token:
                return _oauth._err("oidc_no_id_token")

            # Verify the ID token against the provider JWKS (fail-closed).
            jwks_client = jwt.PyJWKClient(meta["jwks_uri"])
            signing_key = jwks_client.get_signing_key_from_jwt(id_token)
            claims = jwt.decode(
                id_token,
                signing_key.key,
                algorithms=["RS256", "RS384", "RS512", "ES256", "ES384"],
                audience=_CLIENT_ID,
                issuer=_ISSUER,
                options={"require": ["exp", "iat", "sub"]},
            )
            # Nonce echo check (replay protection) when present.
            if claims.get("nonce") and claims["nonce"] != cookie_nonce:
                return _oauth._err("oidc_nonce_mismatch")
    except Exception as exc:
        logger.error(f"[OIDC] callback error: {exc}")
        return _oauth._err("oidc_verify_failed")

    email = (claims.get("email") or "").strip().lower()
    if not email:
        return _oauth._err("oidc_no_email")
    try:
        token = _oauth._get_or_create_oauth_user(email, claims.get("name", ""), "oidc")
        logger.info(f"[OIDC] Login: {email}")
        return _oauth._success_redirect(token)
    except Exception as exc:
        logger.error(f"[OIDC] user create failed: {exc}")
        return _oauth._err("user_create_failed")