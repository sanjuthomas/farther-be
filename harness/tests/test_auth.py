import base64
import json
import time

import httpx
import pytest
import respx
from fastapi import HTTPException
from starlette.requests import Request

from app.auth import (
    access_token_expired,
    build_authorize_redirect,
    create_pkce_pair,
    ensure_fresh_admin_session,
    exchange_code_for_tokens,
    extract_roles_from_access_token,
    refresh_access_token,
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
        stager_base_url="http://stager:8082",
        etl_base_url="http://etl:8086",
        ops_console_base_url="http://ops-console:8085",
        kafka_bootstrap_servers="kafka:29092",
        kafka_connect_url="http://kafka-connect:8083",
        kafka_connector_name="feed-file-connector",
        portfolio_database_url="",
        ops_database_url="",
        session_secret="secret",
        output_dir="/tmp",
        port=8081,
    )


def _token(roles: list[str], *, exp: int | None = None) -> str:
    payload: dict = {"realm_access": {"roles": roles}}
    if exp is not None:
        payload["exp"] = exp
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"hdr.{body}.sig"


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
    assert extract_roles_from_access_token(_token(["admin", "offline_access"])) == [
        "admin",
        "offline_access",
    ]


def test_access_token_expired() -> None:
    assert access_token_expired(_token(["admin"], exp=int(time.time()) - 10))
    assert not access_token_expired(_token(["admin"], exp=int(time.time()) + 3600))
    assert access_token_expired(_token(["admin"]))  # missing exp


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


@respx.mock
async def test_refresh_access_token() -> None:
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(200, json={"access_token": "new-token"})
    )
    payload = await refresh_access_token(_settings(), "refresh-1")
    assert payload["access_token"] == "new-token"


@respx.mock
async def test_ensure_fresh_admin_session_refreshes_expired_token() -> None:
    expired = _token(["admin"], exp=int(time.time()) - 5)
    fresh = _token(["admin"], exp=int(time.time()) + 3600)
    request = Request(
        {
            "type": "http",
            "session": {
                "access_token": expired,
                "refresh_token": "refresh-1",
                "roles": ["admin"],
                "username": "admin",
            },
        }
    )
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": fresh, "refresh_token": "refresh-2", "id_token": "id-2"},
        )
    )
    user = await ensure_fresh_admin_session(request, _settings())
    assert user["access_token"] == fresh
    assert request.session["refresh_token"] == "refresh-2"


async def test_ensure_fresh_admin_session_keeps_valid_token() -> None:
    valid = _token(["admin"], exp=int(time.time()) + 3600)
    request = Request(
        {
            "type": "http",
            "session": {
                "access_token": valid,
                "refresh_token": "refresh-1",
                "roles": ["admin"],
                "username": "admin",
            },
        }
    )
    user = await ensure_fresh_admin_session(request, _settings())
    assert user["access_token"] == valid


@respx.mock
async def test_ensure_fresh_falls_back_to_valid_access_token_when_refresh_fails() -> None:
    valid = _token(["admin"], exp=int(time.time()) + 3600)
    request = Request(
        {
            "type": "http",
            "session": {
                "access_token": valid,
                "refresh_token": "refresh-1",
                "roles": ["admin"],
                "username": "admin",
            },
        }
    )
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(400, text="invalid_token")
    )
    user = await ensure_fresh_admin_session(request, _settings(), force_refresh=True)
    assert user["access_token"] == valid
