from dataclasses import replace

import httpx
import respx

from app.config import Settings
from app.health import (
    actuator_health_urls,
    check_dependencies,
    check_etl,
    check_ingest_api,
    check_kafka,
    check_kafka_connect,
    check_keycloak,
    check_ops_console,
    check_portfolio_ui,
    check_postgres,
    check_stager,
    first_kafka_broker,
    redact_database_url,
)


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
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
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
async def test_check_stager_up() -> None:
    respx.get("http://stager:8082/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    result = await check_stager(_settings())
    assert result.status == "up"
    assert result.name == "stager"
    assert result.healthy == 1
    assert result.replicas == 1
    assert result.detail == "1/1 up"


@respx.mock
async def test_check_etl_up() -> None:
    respx.get("http://etl:8086/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    result = await check_etl(_settings())
    assert result.status == "up"
    assert result.name == "etl"
    assert result.healthy == 1
    assert result.replicas == 1
    assert result.detail == "1/1 up"


def test_actuator_health_urls_from_csv() -> None:
    urls = actuator_health_urls(
        "http://farther-be-stager-1:8082, http://farther-be-stager-2:8082/",
        fallback_base="http://stager:8082",
    )
    assert urls == [
        "http://farther-be-stager-1:8082/actuator/health",
        "http://farther-be-stager-2:8082/actuator/health",
    ]


@respx.mock
async def test_check_stager_replicas() -> None:
    settings = replace(
        _settings(),
        stager_health_urls="http://farther-be-stager-1:8082,http://farther-be-stager-2:8082",
    )
    respx.get("http://farther-be-stager-1:8082/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.get("http://farther-be-stager-2:8082/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    result = await check_stager(settings)
    assert result.status == "up"
    assert result.healthy == 2
    assert result.replicas == 2
    assert result.detail == "2/2 up"


@respx.mock
async def test_check_etl_partial_replicas_down() -> None:
    settings = replace(
        _settings(),
        etl_health_urls=(
            "http://farther-be-etl-1:8086,http://farther-be-etl-2:8086,"
            "http://farther-be-etl-3:8086,http://farther-be-etl-4:8086"
        ),
    )
    for i in range(1, 4):
        respx.get(f"http://farther-be-etl-{i}:8086/actuator/health").mock(
            return_value=httpx.Response(200, json={"status": "UP"})
        )
    respx.get("http://farther-be-etl-4:8086/actuator/health").mock(return_value=httpx.Response(503))
    result = await check_etl(settings)
    assert result.status == "down"
    assert result.healthy == 3
    assert result.replicas == 4
    assert result.detail == "3/4 up"


@respx.mock
async def test_check_ops_console_up() -> None:
    respx.get("http://ops-console:8085/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    result = await check_ops_console(_settings())
    assert result.status == "up"
    assert result.name == "ops-console"


@respx.mock
async def test_check_portfolio_ui_up() -> None:
    respx.get("http://localhost:8095/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    result = await check_portfolio_ui(_settings())
    assert result.status == "up"
    assert result.name == "portfolio-ui"


def test_first_kafka_broker() -> None:
    assert first_kafka_broker("kafka:29092") == ("kafka", 29092)
    assert first_kafka_broker("localhost:9092,other:9092") == ("localhost", 9092)


@respx.mock
async def test_check_kafka_connect_up() -> None:
    respx.get("http://kafka-connect:8083/connectors/feed-file-connector/status").mock(
        return_value=httpx.Response(
            200,
            json={"connector": {"state": "RUNNING"}, "tasks": [{"state": "RUNNING"}]},
        )
    )
    result = await check_kafka_connect(_settings())
    assert result.status == "up"
    assert result.name == "kafka-connect"
    assert "RUNNING" in result.detail


@respx.mock
async def test_check_kafka_connect_down_when_failed() -> None:
    respx.get("http://kafka-connect:8083/connectors/feed-file-connector/status").mock(
        return_value=httpx.Response(
            200,
            json={"connector": {"state": "FAILED"}, "tasks": [{"state": "FAILED"}]},
        )
    )
    result = await check_kafka_connect(_settings())
    assert result.status == "down"


async def test_check_kafka_down_on_bad_host() -> None:
    settings = Settings(
        harness_public_base_url="http://localhost:8081",
        keycloak_public_base_url="http://localhost:8083",
        keycloak_internal_base_url="http://keycloak:8080",
        keycloak_realm="farther",
        keycloak_client_id="harness",
        ingest_api_base_url="http://ingest-api:8080",
        stager_base_url="http://stager:8082",
        etl_base_url="http://etl:8086",
        ops_console_base_url="http://ops-console:8085",
        kafka_bootstrap_servers="127.0.0.1:1",
        kafka_connect_url="http://kafka-connect:8083",
        kafka_connector_name="feed-file-connector",
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        session_secret="secret",
        output_dir="/tmp",
        port=8081,
    )
    result = await check_kafka(settings)
    assert result.status == "down"
    assert result.name == "kafka"


def test_redact_database_url() -> None:
    assert (
        redact_database_url("postgresql://farther:secret@postgres:5432/farther")
        == "postgresql://farther:***@postgres:5432/farther"
    )


async def test_check_postgres_up(monkeypatch) -> None:
    monkeypatch.setattr("app.health.ping_postgres", lambda _dsn: None)
    result = await check_postgres(_settings())
    assert result.status == "up"
    assert result.name == "postgres"
    assert "farther ok" in result.detail
    assert "farther_ops ok" in result.detail
    assert "***" in result.url


async def test_check_postgres_down(monkeypatch) -> None:
    def boom(_dsn: str) -> None:
        raise RuntimeError("connection refused")

    monkeypatch.setattr("app.health.ping_postgres", boom)
    result = await check_postgres(_settings())
    assert result.status == "down"
    assert "connection refused" in result.detail


@respx.mock
async def test_check_dependencies_degraded(monkeypatch) -> None:
    monkeypatch.setattr("app.health.ping_postgres", lambda _dsn: None)
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        return_value=httpx.Response(200, json={"issuer": "http://localhost:8083/realms/farther"})
    )
    respx.get("http://ingest-api:8080/actuator/health").mock(return_value=httpx.Response(503))
    respx.get("http://stager:8082/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.get("http://etl:8086/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.get("http://ops-console:8085/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    respx.get("http://localhost:8095/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    respx.get("http://kafka-connect:8083/connectors/feed-file-connector/status").mock(
        return_value=httpx.Response(
            200,
            json={"connector": {"state": "RUNNING"}, "tasks": [{"state": "RUNNING"}]},
        )
    )
    payload = await check_dependencies(_settings())
    assert payload["status"] == "degraded"
    statuses = {item["name"]: item["status"] for item in payload["services"]}
    assert statuses["keycloak"] == "up"
    assert statuses["ingest-api"] == "down"
    assert statuses["stager"] == "up"
    assert statuses["etl"] == "up"
    assert statuses["ops-console"] == "up"
    assert statuses["portfolio-ui"] == "up"
    assert statuses["postgres"] == "up"
    assert statuses["kafka-connect"] == "up"


@respx.mock
async def test_check_keycloak_down_on_network_error() -> None:
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    result = await check_keycloak(_settings())
    assert result.status == "down"
    assert "connection refused" in result.detail
