import base64
import json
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
        session_secret="test-secret",
        output_dir=str(tmp_path),
        port=8081,
    )


def _admin_token() -> str:
    payload = {"realm_access": {"roles": ["admin"]}}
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
    assert "admin" in home.text


@respx.mock
def test_generate_flow_for_admin(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)

    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(202, json={"event_id": "evt-1", "status": "accepted"})
    )

    response = client.post("/generate", data={"client_count": "2"})
    assert response.status_code == 200
    assert "Checksum (SHA-256)" in response.text
    assert "client-portfolio-" in response.text
    zips = list(tmp_path.glob("client-portfolio-*.zip"))
    assert len(zips) == 1


@respx.mock
def test_generate_rejects_invalid_count(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    _login_as_admin(client)
    response = client.post("/generate", data={"client_count": "0"})
    assert response.status_code == 400
    assert "between 1 and 10000" in response.text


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
    assert "protocol/openid-connect/logout" in response.headers["location"]


def test_logout_without_id_token(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    response = client.post("/logout", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/"
