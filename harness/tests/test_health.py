from pathlib import Path

import httpx
import respx

from app.config import Settings
from app.health import check_dependencies, check_ingest_api, check_keycloak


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


@respx.mock
async def test_check_keycloak_up() -> None:
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        return_value=httpx.Response(200, json={"issuer": "http://localhost:8083/realms/farther"})
    )
    result = await check_keycloak(_settings())
    assert result.status == "up"
    assert result.name == "keycloak"


@respx.mock
async def test_check_ingest_api_up() -> None:
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    result = await check_ingest_api(_settings())
    assert result.status == "up"
    assert result.name == "ingest-api"


@respx.mock
async def test_check_dependencies_degraded() -> None:
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        return_value=httpx.Response(200, json={"issuer": "http://localhost:8083/realms/farther"})
    )
    respx.get("http://ingest-api:8080/actuator/health").mock(return_value=httpx.Response(503))
    payload = await check_dependencies(_settings())
    assert payload["status"] == "degraded"
    statuses = {item["name"]: item["status"] for item in payload["services"]}
    assert statuses["keycloak"] == "up"
    assert statuses["ingest-api"] == "down"


@respx.mock
async def test_check_keycloak_down_on_network_error() -> None:
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    result = await check_keycloak(_settings())
    assert result.status == "down"
    assert "connection refused" in result.detail
