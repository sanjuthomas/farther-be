import base64
import json
import time
from pathlib import Path

import httpx
import respx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        harness_public_base_url="http://testserver",
        keycloak_public_base_url="http://localhost:8083",
        keycloak_internal_base_url="http://keycloak:8080",
        keycloak_realm="farther",
        keycloak_client_id="harness",
        ingest_api_base_url="http://ingest-api:8080",
        stager_base_url="http://stager:8082",
        etl_base_url="http://etl:8086",
        ops_console_base_url="http://ops-console:8085",
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        session_secret="test-secret",
        output_dir=str(tmp_path),
    )


def _admin_token() -> str:
    payload = {
        "realm_access": {"roles": ["admin"]},
        "exp": int(time.time()) + 3600,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"hdr.{body}.sig"


def _login_as_admin(client: TestClient) -> None:
    # Seed PKCE state, then complete callback to establish a real signed session cookie.
    login = client.get("/login", follow_redirects=False)
    assert login.status_code in (302, 307)
    location = login.headers["location"]
    assert "state=" in location
    state = location.split("state=")[1].split("&")[0]

    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "id_token": "id-token",
                "refresh_token": "refresh",
            },
        )
    )
    callback = client.get(f"/auth/callback?code=abc&state={state}", follow_redirects=False)
    assert callback.status_code == 302


def test_health_and_login_page(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    assert client.get("/health").json() == {"status": "ok"}
    home = client.get("/")
    assert home.status_code == 200
    assert "Login with Keycloak" in home.text


def test_login_redirects_to_keycloak(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    response = client.get("/login", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert "realms/farther/protocol/openid-connect/auth" in response.headers["location"]


@respx.mock
def test_auth_callback_and_index_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    home = client.get("/")
    assert home.status_code == 200
    assert "Generate zip" in home.text
    assert "Upload feed zip" in home.text
    assert "Upload zip" in home.text
    assert 'action="/upload"' in home.text
    assert "Load test" in home.text
    assert "Start load test" in home.text
    assert "Stress tests" in home.text
    assert "Start stress test" in home.text
    assert "stress_zip_count" in home.text
    assert "Dependency health" in home.text
    assert 'data-service="stager"' in home.text
    assert 'data-service="ops-console"' in home.text
    assert 'data-service="postgres"' in home.text
    assert 'data-service="slo-dashboard"' in home.text
    assert 'data-service="slo-author"' not in home.text
    assert 'data-service="slo-provisioner"' not in home.text
    assert 'href="http://localhost:8085"' in home.text
    assert 'href="http://localhost:8095"' in home.text
    assert 'href="http://localhost:3000/d/farther-pipeline-slo"' in home.text
    assert 'href="http://localhost:9090/ui/"' not in home.text
    assert 'href="http://localhost:9097/ui/"' not in home.text
    assert 'href="http://localhost:8086/actuator/health"' not in home.text
    assert 'data-service="kafka"' not in home.text
    assert 'data-service="kafka-connect"' not in home.text
    assert "admin" in home.text


@respx.mock
def test_dependencies_health_endpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.health.ping_postgres", lambda _dsn: None)
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.get("http://keycloak:8080/realms/farther/.well-known/openid-configuration").mock(
        return_value=httpx.Response(200, json={"issuer": "http://localhost:8083/realms/farther"})
    )
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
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
    respx.get("http://localhost:3000/api/health").mock(
        return_value=httpx.Response(200, json={"database": "ok"})
    )
    response = client.get("/api/dependencies/health")
    assert response.status_code == 200
    payload = response.json()
    names = {item["name"] for item in payload["services"]}
    assert names == {
        "keycloak",
        "ingest-api",
        "stager",
        "etl",
        "ops-console",
        "portfolio-ui",
        "slo-dashboard",
        "postgres",
    }
    statuses = {item["name"]: item["status"] for item in payload["services"]}
    assert statuses["postgres"] == "up"
    assert payload["status"] == "up"


@respx.mock
def test_generate_flow_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "id_token": "id-token",
                "refresh_token": "refresh-2",
            },
        )
    )

    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(202, json={"event_id": "evt-1", "status": "accepted"})
    )

    response = client.post("/generate", data={"client_count": "2"})
    assert response.status_code == 200
    assert "Checksum (SHA-256)" in response.text
    assert "client-portfolio-" in response.text
    assert "Start integration tests" in response.text
    zips = list(tmp_path.glob("client-portfolio-*.zip"))
    assert len(zips) == 1


@respx.mock
def test_upload_flow_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "id_token": "id-token",
                "refresh_token": "refresh-2",
            },
        )
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(202, json={"event_id": "evt-upload", "status": "accepted"})
    )

    response = client.post(
        "/upload",
        files={"zip_file": ("sample-feed.zip", b"PK\x03\x04payload", "application/zip")},
    )
    assert response.status_code == 200
    assert "Upload feed zip" in response.text
    assert "Landing path:" in response.text
    assert "Checksum (SHA-256)" in response.text
    assert "evt-upload" in response.text
    zips = list(tmp_path.glob("client-portfolio-*-upload-*.zip"))
    assert len(zips) == 1
    assert zips[0].read_bytes() == b"PK\x03\x04payload"


@respx.mock
def test_upload_rejects_non_zip_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "id_token": "id-token",
                "refresh_token": "refresh-2",
            },
        )
    )

    response = client.post(
        "/upload",
        files={"zip_file": ("notes.txt", b"not-a-zip", "text/plain")},
    )
    assert response.status_code == 400
    assert "Upload a .zip file." in response.text
    assert list(tmp_path.iterdir()) == []


@respx.mock
def test_evals_stream_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    # force_refresh on /evals/run hits the token endpoint again
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "id_token": "id-token",
                "refresh_token": "refresh-2",
            },
        )
    )

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )

    def webhook_response(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content.decode("utf-8"))
        path = payload["feed"]["absolute_path"]
        if payload["feed"].get("checksum_algorithm") == "MD5":
            return httpx.Response(
                400,
                json={
                    "event_id": payload["event_id"],
                    "status": "rejected",
                    "message": "Unsupported checksum algorithm 'MD5'. Accepted values: SHA-256",
                },
            )
        if "file_missing" in path or "missing-" in Path(path).name:
            return httpx.Response(
                400,
                json={
                    "event_id": payload["event_id"],
                    "status": "rejected",
                    "message": f"Feed file not found or not a regular file: {path}",
                },
            )
        if payload["feed"]["checksum"] == "0" * 64:
            return httpx.Response(
                422,
                json={
                    "event_id": payload["event_id"],
                    "status": "rejected",
                    "message": "Checksum mismatch: expected=x computed=y",
                },
            )
        return httpx.Response(
            202,
            json={"event_id": payload["event_id"], "status": "accepted", "message": None},
        )

    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        side_effect=webhook_response
    )

    with client.stream("GET", "/evals/run") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "event: suite_started" in body
    assert "event: done" in body
    assert "checksum_match" in body
    assert "checksum_mismatch" in body
    assert "file_missing" in body
    assert "unsupported_checksum_algorithm" in body
    assert "malformed_json_no_partial_write" not in body


@respx.mock
def test_dlq_evals_stream_runs_only_dlq_section(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "refresh_token": "refresh-2",
            },
        )
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202,
            json={"event_id": "evt-dlq", "status": "accepted", "message": None},
        )
    )

    with client.stream("GET", "/evals/run?section=dlq") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "event: suite_started" in body
    assert "event: done" in body
    assert "malformed_json_no_partial_write" in body
    assert "partial_account_feed_dlq" in body
    assert "total_value_rejected" in body
    assert "closed_with_holdings_dlq" in body
    assert "unknown_account_status_dlq" in body
    assert "account_opened_date_immutable_dlq" in body
    assert "missing_field_dlq" in body
    assert "type_mismatch_dlq" in body
    assert "client_id_mismatch_dlq" in body
    assert "checksum_match" not in body


@respx.mock
def test_home_shows_dlq_suite_controls(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    home = client.get("/")
    assert home.status_code == 200
    assert "Start DLQ tests" in home.text
    assert 'id="dlq-log"' in home.text
    assert 'id="run-dlq-evals"' in home.text


@respx.mock
def test_generate_rejects_invalid_count(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": _admin_token(),
                "refresh_token": "refresh-2",
            },
        )
    )
    response = client.post("/generate", data={"client_count": "0"})
    assert response.status_code == 400
    assert "between 1 and 10000" in response.text


@respx.mock
def test_evals_stream_reports_auth_error(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    # Login with an already-expired access token so force_refresh cannot fall back.
    expired_payload = {
        "realm_access": {"roles": ["admin"]},
        "exp": int(time.time()) - 10,
    }
    expired_body = (
        base64.urlsafe_b64encode(json.dumps(expired_payload).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    expired_token = f"hdr.{expired_body}.sig"

    login = client.get("/login", follow_redirects=False)
    state = login.headers["location"].split("state=")[1].split("&")[0]
    respx.post("http://keycloak:8080/realms/farther/protocol/openid-connect/token").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "access_token": expired_token,
                    "id_token": "id-token",
                    "refresh_token": "refresh",
                },
            ),
            httpx.Response(400, text="invalid_grant"),
        ]
    )
    callback = client.get(f"/auth/callback?code=abc&state={state}", follow_redirects=False)
    assert callback.status_code == 302

    with client.stream("GET", "/evals/run") as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "AUTH ERROR" in body
    assert "event: done" in body


def test_auth_callback_rejects_bad_state(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    response = client.get("/auth/callback?code=abc&state=wrong")
    assert response.status_code == 400
    assert "Invalid OAuth callback state" in response.text


@respx.mock
def test_logout_redirects_to_keycloak(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    response = client.post("/logout", follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert "protocol/openid-connect/logout" in location
    assert "client_id=harness" in location
    assert "post_logout_redirect_uri=http%3A%2F%2Ftestserver%2F" in location
    assert "id_token_hint" not in location


def test_logout_without_session_still_hits_keycloak(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    response = client.post("/logout", follow_redirects=False)
    assert response.status_code == 302
    location = response.headers["location"]
    assert "protocol/openid-connect/logout" in location
    assert "client_id=harness" in location
    assert "post_logout_redirect_uri=http%3A%2F%2Ftestserver%2F" in location
