from __future__ import annotations

from pathlib import Path

import httpx
import respx

from app.evals.cases import GOLDEN_CASES, EvalCase, EvalCaseContext, EvalSkipped
from app.evals.runner import EvalRunner


async def _collect(runner: EvalRunner) -> list[dict]:
    events = []
    async for event in runner.run():
        events.append(event.to_dict())
    return events


@respx.mock
async def test_runner_passes_all_golden_cases(tmp_path: Path) -> None:
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )

    seen_paths: set[str] = set()

    def webhook_response(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content.decode("utf-8"))
        path = payload["feed"]["absolute_path"]
        checksum = payload["feed"]["checksum"]
        event_id = payload.get("event_id")
        if not event_id:
            return httpx.Response(
                400,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": "event_id: must not be blank",
                },
            )
        if payload["feed"].get("checksum_algorithm") == "MD5":
            return httpx.Response(
                400,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": "Unsupported checksum algorithm 'MD5'. Accepted values: SHA-256",
                },
            )
        if "file_missing" in path or "missing-" in Path(path).name:
            return httpx.Response(
                400,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": f"Feed file not found or not a regular file: {path}",
                },
            )
        if checksum == "0" * 64:
            return httpx.Response(
                422,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": "Checksum mismatch: expected=... computed=...",
                },
            )
        if path in seen_paths:
            return httpx.Response(
                400,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": f"Feed file already registered for absolute_path: {path}",
                },
            )
        seen_paths.add(path)
        return httpx.Response(
            202,
            json={"event_id": event_id, "status": "accepted", "message": None},
        )

    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        side_effect=webhook_response
    )

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url=None,
    )
    events = await _collect(runner)
    types = [event["type"] for event in events]
    assert "suite_started" in types
    assert "done" in types
    done = next(event for event in events if event["type"] == "done")
    # Pipeline/stager cases skip when portfolio/ops DSN is unset; webhook cases still pass.
    assert done["payload"]["summary"]["passed"] == 6
    assert done["payload"]["summary"]["skipped"] == 8
    assert done["payload"]["summary"]["failed"] == 0
    assert any(
        event["type"] == "log" and "SKIPPED pipeline_e2e" in event["payload"]["message"]
        for event in events
    )
    assert any(
        event["type"] == "log" and "SKIPPED stager_e2e" in event["payload"]["message"]
        for event in events
    )
    assert any(
        event["type"] == "log" and "SKIPPED poison_pill_zip" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_runner_skips_when_ingest_unhealthy(tmp_path: Path) -> None:
    respx.get("http://ingest-api:8080/actuator/health").mock(return_value=httpx.Response(503))
    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["skipped"] == len(GOLDEN_CASES)
    assert done["payload"]["summary"]["passed"] == 0


@respx.mock
async def test_runner_marks_failed_case(tmp_path: Path) -> None:
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(500, text="boom")
    )

    async def always_fail(ctx: EvalCaseContext) -> None:
        await ctx.log("about to fail")
        raise AssertionError("forced failure")

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        cases=[
            EvalCase(
                case_id="forced_fail",
                name="Forced fail",
                description="fails on purpose",
                run=always_fail,
            )
        ],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["failed"] == 1
    assert any(
        event["type"] == "log" and "FAILED forced_fail" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_runner_marks_skipped_case(tmp_path: Path) -> None:
    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )

    async def always_skip(ctx: EvalCaseContext) -> None:
        raise EvalSkipped("not applicable here")

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        cases=[
            EvalCase(
                case_id="forced_skip",
                name="Forced skip",
                description="skips on purpose",
                run=always_skip,
            )
        ],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["skipped"] == 1
    assert any(
        event["type"] == "log" and "SKIPPED forced_skip" in event["payload"]["message"]
        for event in events
    )


def test_golden_cases_include_expected_ids() -> None:
    ids = {case.case_id for case in GOLDEN_CASES}
    assert ids == {
        "checksum_match",
        "checksum_mismatch",
        "file_missing",
        "unsupported_checksum_algorithm",
        "blank_event_id",
        "duplicate_absolute_path",
        "poison_pill_zip",
        "stager_e2e",
        "pipeline_e2e",
        "multi_client_pipeline",
        "entity_version_bump",
        "holding_snapshot",
        "holding_alternating",
        "client_profile_change",
    }


@respx.mock
async def test_poison_pill_zip_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timezone

    from app.evals.ops_probe import FailedWebhookSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-poison", "status": "accepted", "message": None}
        )
    )

    async def immediate_failed(*_args, **_kwargs) -> FailedWebhookSnapshot:
        return FailedWebhookSnapshot(
            status="FAILED",
            attempt_count=3,
            last_error="Zip entry escapes extract directory: ../poison.json",
            failed_at=datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc),
            feed_files=0,
        )

    monkeypatch.setattr("app.evals.cases.wait_for_webhook_failed", immediate_failed)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "poison_pill_zip"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Poison pill ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_stager_e2e_passes_with_ops_url(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-stager", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.2),
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "stager_e2e"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1


@respx.mock
async def test_multi_client_pipeline_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import PortfolioSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-multi", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            3,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=2.0),
            processed_at=recorded + timedelta(seconds=2.5),
        )

    async def immediate_run(*_args, **_kwargs) -> PortfolioSnapshot:
        return PortfolioSnapshot(1, 3, 6, 9, 4)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_run_portfolio", immediate_run)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "multi_client_pipeline"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Multi-client e2e ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_entity_version_bump_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import EntityVersion, PortfolioVersionSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-bump", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    versions = iter([1, 2])

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def next_version(*_args, **kwargs) -> PortfolioVersionSnapshot:
        version = next(versions)
        closed = max(0, version - 1)
        entity = EntityVersion(version, closed)
        account_ids = list(kwargs.get("account_ids") or [])
        cusips = list(kwargs.get("cusips") or [])
        expected_holdings = int(kwargs.get("expected_holdings") or 0)
        return PortfolioVersionSnapshot(
            advisor=entity,
            client=entity,
            accounts=tuple(entity for _ in account_ids),
            securities=tuple(entity for _ in cusips),
            holdings=tuple(entity for _ in range(expected_holdings)),
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_portfolio_versions", next_version)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "entity_version_bump"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Entity version bump ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_client_profile_change_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import CurrentClient

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-profile", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    profiles = iter(
        [
            CurrentClient("CLT-x-1", "Ada", "Lovelace", "ada.lovelace.x@example.com", 1),
            CurrentClient("CLT-x-1", "Ada", "King", "ada.king.x@example.com", 2),
        ]
    )

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def next_profile(*_args, **_kwargs) -> CurrentClient:
        return next(profiles)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_current_client", next_profile)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "client_profile_change"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log"
        and "Client profile change ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_holding_alternating_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import EntityVersion

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-alt", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def immediate_holdings(*_args, **kwargs):
        return set(kwargs.get("expected_current_cusips") or set())

    async def closed_only(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(0, 1)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.fetch_holding_version", closed_only)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "holding_alternating"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log"
        and "Holding alternating ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_holding_snapshot_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import EntityVersion

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-hold", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def immediate_holdings(*_args, **kwargs):
        return set(kwargs.get("expected_current_cusips") or set())

    async def closed_or_current(*_args, **kwargs) -> EntityVersion:
        # Soft-delete assertions expect current=0 with at least one closed row.
        return EntityVersion(0, 1)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.fetch_holding_version", closed_or_current)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "holding_snapshot"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Holding snapshot ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_pipeline_e2e_logs_duration(tmp_path: Path, monkeypatch) -> None:
    from app.evals.portfolio_probe import PortfolioSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-e2e", "status": "accepted", "message": None}
        )
    )

    from datetime import datetime, timedelta, timezone

    from app.evals.ops_probe import StagerSnapshot

    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=5.0),
            processed_at=recorded + timedelta(seconds=5.05),
        )

    async def immediate_ready(*_args, **_kwargs) -> PortfolioSnapshot:
        return PortfolioSnapshot(1, 1, 2, 3, 2)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_portfolio", immediate_ready)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        cases=[case for case in GOLDEN_CASES if case.case_id == "pipeline_e2e"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    log_messages = [
        event["payload"]["message"]
        for event in events
        if event["type"] == "log"
    ]
    assert any("E2E stage generate:" in message for message in log_messages)
    assert any("E2E stage webhook:" in message for message in log_messages)
    assert any(
        "E2E stage stager:" in message
        and "claim=" in message
        and "process=" in message
        for message in log_messages
    )
    assert any("E2E stage portfolio:" in message for message in log_messages)
    assert any(
        "E2E duration:" in message
        and "generate=" in message
        and "webhook=" in message
        and "stager=" in message
        and "claim=" in message
        and "process=" in message
        and "portfolio=" in message
        for message in log_messages
    )
