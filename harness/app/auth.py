from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request, status

from app.config import Settings

# Refresh a bit before expiry to avoid race with webhook calls.
_TOKEN_REFRESH_SKEW_SECONDS = 30


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def create_pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def build_authorize_redirect(settings: Settings, state: str, code_challenge: str) -> str:
    query = urlencode(
        {
            "client_id": settings.keycloak_client_id,
            "response_type": "code",
            "scope": "openid profile email",
            "redirect_uri": settings.callback_url,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{settings.oidc_authorize_url}?{query}"


async def exchange_code_for_tokens(
    settings: Settings,
    code: str,
    code_verifier: str,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    data = {
        "grant_type": "authorization_code",
        "client_id": settings.keycloak_client_id,
        "code": code,
        "redirect_uri": settings.callback_url,
        "code_verifier": code_verifier,
    }
    return await _post_token(settings, data, client)


async def refresh_access_token(
    settings: Settings,
    refresh_token: str,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    data = {
        "grant_type": "refresh_token",
        "client_id": settings.keycloak_client_id,
        "refresh_token": refresh_token,
    }
    return await _post_token(settings, data, client)


async def password_grant_access_token(
    settings: Settings,
    *,
    username: str,
    password: str,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Resource-owner password grant for headless golden evals / CI automation."""
    data = {
        "grant_type": "password",
        "client_id": settings.keycloak_client_id,
        "username": username,
        "password": password,
    }
    if client is None:
        async with httpx.AsyncClient(timeout=30.0) as owned_client:
            response = await owned_client.post(settings.oidc_token_url, data=data)
    else:
        response = await client.post(settings.oidc_token_url, data=data)

    if response.status_code >= 400:
        raise RuntimeError(f"Password grant failed: {response.status_code} {response.text}")
    payload = response.json()
    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token.strip():
        raise RuntimeError("Password grant response missing access_token")
    roles = extract_roles_from_access_token(access_token)
    if "admin" not in roles:
        raise RuntimeError(f"Password grant token missing admin role (roles={roles})")
    return access_token


async def _post_token(
    settings: Settings,
    data: dict[str, str],
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    if client is None:
        async with httpx.AsyncClient(timeout=30.0) as owned_client:
            response = await owned_client.post(settings.oidc_token_url, data=data)
    else:
        response = await client.post(settings.oidc_token_url, data=data)

    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token request failed: {response.text}",
        )
    return response.json()


def decode_jwt_payload(access_token: str) -> dict[str, Any]:
    try:
        parts = access_token.split(".")
        if len(parts) < 2:
            return {}
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


def access_token_expired(
    access_token: str, skew_seconds: int = _TOKEN_REFRESH_SKEW_SECONDS
) -> bool:
    payload = decode_jwt_payload(access_token)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        return True
    return time.time() >= (float(exp) - skew_seconds)


def extract_roles_from_access_token(access_token: str) -> list[str]:
    """Best-effort decode of JWT payload for realm roles (no signature verify)."""
    payload = decode_jwt_payload(access_token)
    realm_access = payload.get("realm_access") or {}
    roles = realm_access.get("roles") or []
    return [role for role in roles if isinstance(role, str)]


def require_admin_session(request: Request) -> dict[str, Any]:
    session = request.session
    access_token = session.get("access_token")
    roles = session.get("roles") or []
    if not access_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Login required")
    if "admin" not in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return {
        "access_token": access_token,
        "username": session.get("username", "unknown"),
        "roles": roles,
    }


async def ensure_fresh_admin_session(
    request: Request,
    settings: Settings,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return admin session, refreshing the access token when expired/near-expiry.

    Use force_refresh=True before calling ingest-api so tokens stay valid after Keycloak restarts.
    If refresh fails but the current access token is still within its lifetime, keep using it.
    """
    session_user = require_admin_session(request)
    access_token = session_user["access_token"]
    token_is_expired = access_token_expired(access_token)
    if not force_refresh and not token_is_expired:
        return session_user

    refresh_token = request.session.get("refresh_token")
    if not refresh_token:
        if not token_is_expired:
            return session_user
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please log in again.",
        )

    try:
        token_payload = await refresh_access_token(settings, refresh_token)
    except HTTPException as exc:
        if not token_is_expired:
            return session_user
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired (token refresh failed). Please log in again.",
        ) from exc

    new_access_token = token_payload.get("access_token")
    if not new_access_token:
        if not token_is_expired:
            return session_user
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token refresh failed. Please log in again.",
        )

    roles = extract_roles_from_access_token(new_access_token)
    if "admin" not in roles:
        request.session.clear()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")

    request.session["access_token"] = new_access_token
    if token_payload.get("refresh_token"):
        request.session["refresh_token"] = token_payload["refresh_token"]
    if token_payload.get("id_token"):
        request.session["id_token"] = token_payload["id_token"]
    request.session["roles"] = roles
    request.session["username"] = "admin"

    return {
        "access_token": new_access_token,
        "username": "admin",
        "roles": roles,
    }
