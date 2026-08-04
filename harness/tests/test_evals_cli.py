import base64
import json

import httpx
import pytest
import respx

from app.auth import password_grant_access_token
from app.config import Settings
from app.evals import cli as eval_cli
from app.evals.models import EvalSummary


def _settings() -> Settings:
    return Settings(
        harness_public_base_url="http://localhost:8081",
        keycloak_public_base_url="http://localhost:8083",
        keycloak_internal_base_url="http://localhost:8083",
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


def _token(roles: list[str]) -> str:
    payload = {"realm_access": {"roles": roles}}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    return f"hdr.{body}.sig"


@respx.mock
@pytest.mark.asyncio
async def test_password_grant_access_token_ok() -> None:
    token = _token(["admin"])
    respx.post("http://localhost:8083/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
    )
    got = await password_grant_access_token(_settings(), username="admin", password="admin")
    assert got == token


@respx.mock
@pytest.mark.asyncio
async def test_password_grant_rejects_non_admin() -> None:
    token = _token(["user"])
    respx.post("http://localhost:8083/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(200, json={"access_token": token})
    )
    with pytest.raises(RuntimeError, match="admin role"):
        await password_grant_access_token(_settings(), username="admin", password="admin")


@respx.mock
@pytest.mark.asyncio
async def test_password_grant_http_error() -> None:
    respx.post("http://localhost:8083/realms/farther/protocol/openid-connect/token").mock(
        return_value=httpx.Response(401, text="bad creds")
    )
    with pytest.raises(RuntimeError, match="Password grant failed"):
        await password_grant_access_token(_settings(), username="admin", password="nope")


@pytest.mark.asyncio
async def test_run_suite_fails_on_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeRunner:
        def __init__(self, **_kwargs) -> None:
            pass

        async def run(self):
            from app.evals.models import EvalEvent

            yield EvalEvent(type="log", payload={"message": "hi"})
            yield EvalEvent(
                type="done",
                payload={
                    "summary": {
                        "passed": 1,
                        "failed": 0,
                        "skipped": 1,
                        "running": 0,
                        "pending": 0,
                        "total": 2,
                    }
                },
            )

    monkeypatch.setattr(eval_cli, "EvalRunner", FakeRunner)
    monkeypatch.setattr(eval_cli, "cases_for_section", lambda _s: [])

    with pytest.raises(SystemExit) as exc:
        await eval_cli.run_suite(
            section="dlq",
            access_token="tok",
            ingest_api_base_url="http://ingest",
            output_dir=eval_cli.Path("/tmp"),
            portfolio_database_url=None,
            ops_database_url=None,
            ops_console_base_url=None,
            fail_on_skip=True,
        )
    assert exc.value.code == 1


@pytest.mark.asyncio
async def test_async_main_runs_all_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_grant(*_a, **_k) -> str:
        return "tok"

    async def fake_run_suite(**kwargs) -> EvalSummary:
        calls.append(kwargs["section"])
        return EvalSummary(passed=1, failed=0, skipped=0, total=1)

    monkeypatch.setattr(eval_cli, "password_grant_access_token", fake_grant)
    monkeypatch.setattr(eval_cli, "load_settings", _settings)
    monkeypatch.setattr(eval_cli, "run_suite", fake_run_suite)

    code = await eval_cli.async_main(["--section", "all", "--fail-on-skip"])
    assert code == 0
    assert calls == ["integration", "dlq"]
