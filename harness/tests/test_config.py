from app.config import Settings, load_settings


def test_load_settings_defaults(monkeypatch) -> None:
    monkeypatch.delenv("HARNESS_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("KEYCLOAK_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("KEYCLOAK_INTERNAL_BASE_URL", raising=False)
    settings = load_settings()
    assert settings.keycloak_realm == "farther"
    assert settings.oidc_logout_url.endswith("/logout")
    assert settings.callback_url.endswith("/auth/callback")


def test_settings_urls() -> None:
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
        portfolio_database_url="",
        ops_database_url="",
        session_secret="secret",
        output_dir="/tmp",
    )
    assert "openid-connect/auth" in settings.oidc_authorize_url
    assert settings.oidc_token_url.startswith("http://keycloak:8080")
    links = settings.health_ui_links()
    assert links["ops-console"] == "http://localhost:8085"
    assert links["slo-dashboard"].endswith("/d/farther-pipeline-slo")
    assert "etl" not in links
