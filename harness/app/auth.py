from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request, status

from app.config import Settings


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
    if client is None:
        async with httpx.AsyncClient(timeout=30.0) as owned_client:
            response = await owned_client.post(settings.oidc_token_url, data=data)
    else:
        response = await client.post(settings.oidc_token_url, data=data)

    if response.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token exchange failed: {response.text}",
        )
    return response.json()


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


def extract_roles_from_access_token(access_token: str) -> list[str]:
    """Best-effort decode of JWT payload for realm roles (no signature verify)."""
    try:
        parts = access_token.split(".")
        if len(parts) < 2:
            return []
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        import json

        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        realm_access = payload.get("realm_access") or {}
        roles = realm_access.get("roles") or []
        return [role for role in roles if isinstance(role, str)]
    except Exception:
        return []
