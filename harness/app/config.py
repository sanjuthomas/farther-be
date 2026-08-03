from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    harness_public_base_url: str
    keycloak_public_base_url: str
    keycloak_internal_base_url: str
    keycloak_realm: str
    keycloak_client_id: str
    ingest_api_base_url: str
    stager_base_url: str
    etl_base_url: str
    ops_console_base_url: str
    kafka_bootstrap_servers: str
    kafka_connect_url: str
    kafka_connector_name: str
    portfolio_database_url: str
    ops_database_url: str
    session_secret: str
    output_dir: str
    port: int
    # Comma-separated base URLs for replica health (e.g. farther-be-stager-1:8082,…).
    # Empty → fall back to stager_base_url / etl_base_url (single probe).
    stager_health_urls: str = ""
    etl_health_urls: str = ""
    portfolio_ui_base_url: str = "http://localhost:8095"

    @property
    def oidc_authorize_url(self) -> str:
        return (
            f"{self.keycloak_public_base_url}/realms/{self.keycloak_realm}"
            "/protocol/openid-connect/auth"
        )

    @property
    def oidc_token_url(self) -> str:
        return (
            f"{self.keycloak_internal_base_url}/realms/{self.keycloak_realm}"
            "/protocol/openid-connect/token"
        )

    @property
    def oidc_userinfo_url(self) -> str:
        return (
            f"{self.keycloak_internal_base_url}/realms/{self.keycloak_realm}"
            "/protocol/openid-connect/userinfo"
        )

    @property
    def oidc_logout_url(self) -> str:
        return (
            f"{self.keycloak_public_base_url}/realms/{self.keycloak_realm}"
            "/protocol/openid-connect/logout"
        )

    @property
    def oidc_issuer(self) -> str:
        return f"{self.keycloak_public_base_url}/realms/{self.keycloak_realm}"

    @property
    def callback_url(self) -> str:
        return f"{self.harness_public_base_url}/auth/callback"


def load_settings() -> Settings:
    return Settings(
        harness_public_base_url=os.getenv("HARNESS_PUBLIC_BASE_URL", "http://localhost:8081"),
        keycloak_public_base_url=os.getenv("KEYCLOAK_PUBLIC_BASE_URL", "http://localhost:8083"),
        keycloak_internal_base_url=os.getenv(
            "KEYCLOAK_INTERNAL_BASE_URL",
            os.getenv("KEYCLOAK_PUBLIC_BASE_URL", "http://localhost:8083"),
        ),
        keycloak_realm=os.getenv("KEYCLOAK_REALM", "farther"),
        keycloak_client_id=os.getenv("KEYCLOAK_CLIENT_ID", "harness"),
        ingest_api_base_url=os.getenv("INGEST_API_BASE_URL", "http://localhost:8080"),
        stager_base_url=os.getenv("STAGER_BASE_URL", "http://localhost:8082"),
        etl_base_url=os.getenv("ETL_BASE_URL", "http://localhost:8086"),
        ops_console_base_url=os.getenv("OPS_CONSOLE_BASE_URL", "http://localhost:8085"),
        kafka_bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
        kafka_connect_url=os.getenv("KAFKA_CONNECT_URL", "http://localhost:8084"),
        kafka_connector_name=os.getenv("KAFKA_CONNECTOR_NAME", "feed-file-connector"),
        portfolio_database_url=os.getenv(
            "PORTFOLIO_DATABASE_URL",
            "postgresql://farther:farther@localhost:5433/farther",
        ),
        ops_database_url=os.getenv(
            "OPS_DATABASE_URL",
            "postgresql://farther:farther@localhost:5433/farther_ops",
        ),
        session_secret=os.getenv("SESSION_SECRET", "change-me-local-dev-only"),
        output_dir=os.getenv("OUTPUT_DIR", "/farther-feed/landing"),
        port=int(os.getenv("HARNESS_PORT", "8081")),
        stager_health_urls=os.getenv("STAGER_HEALTH_URLS", ""),
        etl_health_urls=os.getenv("ETL_HEALTH_URLS", ""),
        portfolio_ui_base_url=os.getenv("PORTFOLIO_UI_BASE_URL", "http://localhost:8095"),
    )
