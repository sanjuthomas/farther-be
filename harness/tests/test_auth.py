import base64
import json

import httpx
import pytest
import respx
from fastapi import HTTPException
from starlette.requests import Request

from app.auth import (
    build_authorize_redirect,
    create_pkce_pair,
    exchange_code_for_tokens,
    extract_roles_from_access_token,
    require_admin_session,
)
from app.config import Settings


def _settings() -> Settings:
    return Settings(
        harness_public_base_url="http://localhost:8081",
        keycloak_public_base_url="http://localhost:8083",
        keycloak_internal_base_url="http://keycloak:8080",
        keycloak_realm="farther",
        keycloak_client_id="harness",
        ingest_api_base_url="http://ingest-api:8080",
        session_secret="secret",
        output_dir="/tmp",
        port=8081,
    )


def test_create_pkce_pair() -> None:
    verifier, challenge = create_pkce_pair()
    assert verifier
    assert challenge
    assert verifier != challenge


def test_build_authorize_redirect_uses_pkce() -> None:
    url = build_authorize_redirect(_settings(), "state-1", "challenge-1")
    assert url.startswith("http://localhost:8083/realms/farther/protocol/openid-connect/auth?")
    assert "code_challenge=challenge-1" in url
    assert "code_challenge_method=S256" in url
    assert "client_id=harness" in url


def test_extract_roles_from_access_token() -> None:
    payload = {
        "realm_access": {"roles": ["admin", "offline_access"]},
    }
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    token = f"header.{body}.sig"
    assert extract_roles_from_access_token(token) == ["admin", "offline_access"]


def test_require_admin_session() -> None:
    scope = {
        "type": "http",
        "session": {"access_token": "tok", "roles": ["admin"], "username": "admin"},
    }
    request = Request(scope)
    user = require_admin_session(request)
    assert user["access_token"] == "tok"


def test_require_admin_session_rejects_missing_token() -> None:
    request = Request({"type": "http", "session": {}})
    with pytest.raises(HTTPException) as exc:
        require_admin_session(request)
    assert exc.value.status_code == 401


def test_require_admin_session_rejects_non_admin() -> None:
    request = Request({"type": "http", "session": {"access_token": "tok", "roles": ["viewer"]}})
    with pytest.raises(HTTPException) as exc:
        require_admin_session(request)
    assert exc.value.status_code == 403


@respx.mock
async def test_exchange_code_for_tokens() -> None:
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(200, json={"access_token": "abc"})
    )
    payload = await exchange_code_for_tokens(_settings(), "code", "verifier")
    assert payload["access_token"] == "abc"
