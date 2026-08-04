from __future__ import annotations

from datetime import UTC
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
    # event_id → absolute_path for at-least-once idempotent re-POST
    accepted_by_event_id: dict[str, str] = {}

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
        registered = accepted_by_event_id.get(event_id)
        if registered is not None:
            if registered == path:
                return httpx.Response(
                    202,
                    json={"event_id": event_id, "status": "accepted", "message": None},
                )
            return httpx.Response(
                400,
                json={
                    "event_id": event_id,
                    "status": "rejected",
                    "message": (
                        "event_id already registered with a different absolute_path: " + path
                    ),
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
        accepted_by_event_id[event_id] = path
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
    # Pipeline/stager/view cases skip when portfolio/ops DSN is unset; webhook cases still pass.
    webhook_only_passes = 7
    assert done["payload"]["summary"]["passed"] == webhook_only_passes
    assert done["payload"]["summary"]["skipped"] == len(GOLDEN_CASES) - webhook_only_passes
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
    assert any(
        event["type"] == "log"
        and "SKIPPED staging_checksum_failed_dlq" in event["payload"]["message"]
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


def test_golden_cases_have_labels() -> None:
    from app.evals.cases import all_labels

    assert all(case.labels for case in GOLDEN_CASES)
    # Shared labels across cases (many cases per label).
    by_label: dict[str, int] = {}
    for case in GOLDEN_CASES:
        assert len(case.labels) == len(set(case.labels))
        for lab in case.labels:
            by_label[lab] = by_label.get(lab, 0) + 1
    assert by_label["dlq"] >= 2
    assert by_label["view"] >= 2
    assert by_label["accounts"] >= 2
    assert "immutable" in by_label
    assert all_labels(section="dlq") == sorted(
        {lab for case in GOLDEN_CASES if case.section == "dlq" for lab in case.labels}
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
        "duplicate_event_id_idempotent",
        "poison_pill_zip",
        "staging_checksum_failed_dlq",
        "stager_e2e",
        "pipeline_e2e",
        "multi_client_pipeline",
        "entity_version_bump",
        "duplicate_payload_checksum_skip",
        "holding_snapshot",
        "holding_alternating",
        "client_profile_change",
        "client_advisor_change",
        "malformed_json_no_partial_write",
        "view_snapshot_matches_feed",
        "view_no_cross_feed_security_blowup",
        "view_as_of_date_isolation",
        "view_three_day_holding_changes",
        "view_multi_account_grouping",
        "view_after_sell_and_readd",
        "view_empty_holdings_day",
        "account_status_lifecycle",
        "account_status_aliases",
        "total_value_rejected",
        "future_last_updated_dlq",
        "closed_with_holdings_dlq",
        "unknown_account_status_dlq",
        "account_opened_date_immutable_dlq",
        "account_type_immutable_dlq",
        "account_custodian_immutable_dlq",
        "account_client_id_immutable_dlq",
        "missing_field_dlq",
        "type_mismatch_dlq",
        "type_mismatch_dlq_repair_resubmit",
        "client_id_mismatch_dlq",
        "account_balances_update",
        "security_cusip_identity",
        "holding_cross_account_isolation",
        "partial_account_feed_dlq",
        "duplicate_holding_cusip_in_account",
        "at_most_one_current_row",
    }
    dlq_ids = {case.case_id for case in GOLDEN_CASES if case.section == "dlq"}
    assert dlq_ids == {
        "poison_pill_zip",
        "staging_checksum_failed_dlq",
        "partial_account_feed_dlq",
        "malformed_json_no_partial_write",
        "total_value_rejected",
        "future_last_updated_dlq",
        "closed_with_holdings_dlq",
        "unknown_account_status_dlq",
        "account_opened_date_immutable_dlq",
        "account_type_immutable_dlq",
        "account_custodian_immutable_dlq",
        "account_client_id_immutable_dlq",
        "missing_field_dlq",
        "type_mismatch_dlq",
        "type_mismatch_dlq_repair_resubmit",
        "client_id_mismatch_dlq",
    }
    assert all(
        case.section == "integration" for case in GOLDEN_CASES if case.case_id not in dlq_ids
    )


def test_cases_for_section_filters_dlq() -> None:
    from app.evals.cases import cases_for_section

    dlq = cases_for_section("dlq")
    integration = cases_for_section("integration")
    assert {case.case_id for case in dlq} == {
        "poison_pill_zip",
        "staging_checksum_failed_dlq",
        "partial_account_feed_dlq",
        "malformed_json_no_partial_write",
        "total_value_rejected",
        "future_last_updated_dlq",
        "closed_with_holdings_dlq",
        "unknown_account_status_dlq",
        "account_opened_date_immutable_dlq",
        "account_type_immutable_dlq",
        "account_custodian_immutable_dlq",
        "account_client_id_immutable_dlq",
        "missing_field_dlq",
        "type_mismatch_dlq",
        "type_mismatch_dlq_repair_resubmit",
        "client_id_mismatch_dlq",
    }
    assert all(case.section == "dlq" for case in dlq)
    assert all(case.section == "integration" for case in integration)
    assert len(dlq) + len(integration) == len(GOLDEN_CASES)


@respx.mock
async def test_poison_pill_zip_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime

    from app.evals.ops_probe import FailedWebhookSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-poison", "status": "accepted", "message": None}
        )
    )

    from app.evals.ops_probe import FeedDlqRow

    async def immediate_failed(*_args, **_kwargs) -> FailedWebhookSnapshot:
        return FailedWebhookSnapshot(
            status="FAILED",
            attempt_count=3,
            last_error="Zip entry escapes extract directory: ../poison.json",
            failed_at=datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC),
            feed_files=0,
        )

    async def immediate_staging_dlq(*_args, **_kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=42,
            client_id=None,
            error_code="STAGING_FAILED",
            detail="Zip entry escapes extract directory: ../poison.json",
            absolute_path="/farther-feed/landing/poison.zip",
        )

    monkeypatch.setattr("app.evals.cases.wait_for_webhook_failed", immediate_failed)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq_for_event", immediate_staging_dlq)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "poison_pill_zip"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Staging failure ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_staging_checksum_failed_dlq_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime

    from app.evals.ops_probe import FailedWebhookSnapshot, FeedDlqRow

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-tamper", "status": "accepted", "message": None}
        )
    )

    async def immediate_failed(*_args, **_kwargs) -> FailedWebhookSnapshot:
        return FailedWebhookSnapshot(
            status="FAILED",
            attempt_count=3,
            last_error="Checksum mismatch at stage time for /x.zip expected=abc computed=def",
            failed_at=datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC),
            feed_files=0,
        )

    async def immediate_staging_dlq(*_args, **_kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=43,
            client_id=None,
            error_code="STAGING_FAILED",
            detail="Checksum mismatch at stage time",
            absolute_path="/farther-feed/landing/tamper.zip",
        )

    monkeypatch.setattr("app.evals.cases.wait_for_webhook_failed", immediate_failed)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq_for_event", immediate_staging_dlq)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "staging_checksum_failed_dlq"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Staging failure ok:" in event["payload"]["message"]
        for event in events
    )
    assert any(
        event["type"] == "log"
        and "Tampered landing zip after accept" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_stager_e2e_passes_with_ops_url(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import StagerSnapshot

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-stager", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "stager_e2e"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1


@respx.mock
async def test_multi_client_pipeline_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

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
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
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
    from datetime import datetime, timedelta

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
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    loads = {"n": 0}

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    def _snapshot(
        *,
        account_ids: list,
        cusips: list,
        holding_n: int,
        account_holding_version: int,
    ) -> PortfolioVersionSnapshot:
        identity = EntityVersion(1, 0)
        bumped = EntityVersion(account_holding_version, max(0, account_holding_version - 1))
        return PortfolioVersionSnapshot(
            advisor=identity,
            client=identity,
            accounts=tuple(bumped for _ in account_ids) or (bumped,),
            securities=tuple(identity for _ in cusips) or (identity,),
            holdings=tuple(bumped for _ in range(max(1, holding_n))),
        )

    async def first_load_versions(*_args, **kwargs) -> PortfolioVersionSnapshot:
        return _snapshot(
            account_ids=list(kwargs.get("account_ids") or []),
            cusips=list(kwargs.get("cusips") or []),
            holding_n=int(kwargs.get("expected_holdings") or 1),
            account_holding_version=1,
        )

    async def selective_snapshot(*_args, **kwargs) -> PortfolioVersionSnapshot:
        loads["n"] += 1
        # First poll after reload still looks like v1; second poll shows account/holding v2.
        version = 1 if loads["n"] < 2 else 2
        account_ids = list(kwargs.get("account_ids") or [])
        cusips = list(kwargs.get("cusips") or [])
        holding_n = max(1, len(account_ids) * max(1, len(cusips)))
        return _snapshot(
            account_ids=account_ids,
            cusips=cusips,
            holding_n=holding_n,
            account_holding_version=version,
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_portfolio_versions", first_load_versions)
    monkeypatch.setattr("app.evals.cases.fetch_portfolio_version_snapshot", selective_snapshot)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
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
async def test_duplicate_payload_checksum_skip_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import (
        FeedFileProcessedSnapshot,
        FeedPayloadAppliedRow,
        StagerSnapshot,
    )
    from app.evals.portfolio_probe import EntityVersion, PortfolioVersionSnapshot

    event_ids = {"n": 0}
    outbox_ids = {"n": 0}

    def _next_event_id() -> str:
        event_ids["n"] += 1
        return f"evt-dedupe-{event_ids['n']}"

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        side_effect=lambda request: httpx.Response(
            202,
            json={"event_id": _next_event_id(), "status": "accepted", "message": None},
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def immediate_feed_processed(*_args, **kwargs) -> FeedFileProcessedSnapshot:
        outbox_ids["n"] += 1
        n = outbox_ids["n"]
        return FeedFileProcessedSnapshot(
            feed_file_id=n,
            event_id=str(kwargs.get("event_id") or f"evt-{n}"),
            client_id=str(kwargs.get("client_id") or "CLT"),
            processed_at=recorded + timedelta(seconds=2.0),
            attempt_count=0,
            terminal_outcome="loaded" if n == 1 else "duplicate_payload",
            payload_checksum="abc",
        )

    async def first_versions(*_args, **kwargs) -> PortfolioVersionSnapshot:
        account_ids = list(kwargs.get("account_ids") or ["ACC"])
        cusips = list(kwargs.get("cusips") or ["CUSIP"])
        holding_n = int(kwargs.get("expected_holdings") or 1)
        identity = EntityVersion(1, 0)
        return PortfolioVersionSnapshot(
            advisor=identity,
            client=identity,
            accounts=tuple(identity for _ in account_ids),
            securities=tuple(identity for _ in cusips),
            holdings=tuple(identity for _ in range(holding_n)),
        )

    async def stable_snapshot(*_args, **kwargs) -> PortfolioVersionSnapshot:
        account_ids = list(kwargs.get("account_ids") or ["ACC"])
        cusips = list(kwargs.get("cusips") or ["CUSIP"])
        # Snapshot builder uses holding_offsets=[0,1] → 2 securities + cash → 3 holdings.
        holding_n = max(1, len(account_ids) * 3)
        identity = EntityVersion(1, 0)
        return PortfolioVersionSnapshot(
            advisor=identity,
            client=identity,
            accounts=tuple(identity for _ in account_ids),
            securities=tuple(identity for _ in cusips),
            holdings=tuple(identity for _ in range(holding_n)),
        )

    applied_calls = {"n": 0}

    async def payload_applied(*_args, **_kwargs) -> FeedPayloadAppliedRow:
        applied_calls["n"] += 1
        return FeedPayloadAppliedRow(
            checksum="abc",
            checksum_algorithm="SHA-256",
            feed_file_id=1,
            client_id="CLT",
        )

    async def no_dlq(*_args, **_kwargs) -> int:
        return 0

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_file_processed", immediate_feed_processed)
    monkeypatch.setattr("app.evals.cases.wait_for_portfolio_versions", first_versions)
    monkeypatch.setattr("app.evals.cases.fetch_portfolio_version_snapshot", stable_snapshot)
    monkeypatch.setattr("app.evals.cases.fetch_payload_applied", payload_applied)
    monkeypatch.setattr("app.evals.cases.count_feed_dlq_for_client", no_dlq)
    monkeypatch.setattr("app.evals.cases._client_json_sha256", lambda _payload: "abc")
    monkeypatch.setattr("app.evals.cases._zip_entry_sha256", lambda *_a, **_k: "abc")

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "duplicate_payload_checksum_skip"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert applied_calls["n"] >= 2
    assert any(
        event["type"] == "log"
        and "Duplicate payload checksum skip ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_client_profile_change_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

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
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    profiles = iter(
        [
            CurrentClient("CLT-x-1", "Ada", "Lovelace", "ada.lovelace.x@example.com", 1, "ADV-x-1"),
            CurrentClient("CLT-x-1", "Ada", "King", "ada.king.x@example.com", 2, "ADV-x-1"),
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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "client_profile_change"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Client profile change ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_client_advisor_and_malformed_json_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import FeedDlqRow, StagerSnapshot
    from app.evals.portfolio_probe import CurrentClient, EntityVersion

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-adv", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    case_ids = {"client_advisor_change", "malformed_json_no_partial_write"}

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def immediate_client(*_args, **kwargs) -> CurrentClient:
        advisor = kwargs.get("advisor_id") or "ADV-x-1"
        version = (
            int(kwargs["exact_version"])
            if kwargs.get("exact_version") is not None
            else int(kwargs.get("min_version") or 1)
        )
        return CurrentClient(
            kwargs["client_id"],
            kwargs.get("first_name") or "Casey",
            kwargs.get("last_name") or "Client",
            kwargs.get("email") or "casey@example.com",
            version,
            advisor,
        )

    async def immediate_advisor(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(1, 0)

    async def immediate_holdings(*_args, **kwargs):
        return set(kwargs.get("expected_current_cusips") or set())

    async def immediate_dlq(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=9,
            client_id=kwargs["client_id"],
            error_code=kwargs["error_code"],
            detail="Unexpected end-of-input",
            absolute_path="/x",
        )

    async def account_versions(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(1, 0)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_current_client", immediate_client)
    monkeypatch.setattr("app.evals.cases.wait_for_current_advisor", immediate_advisor)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq", immediate_dlq)
    monkeypatch.setattr("app.evals.cases.fetch_account_version", account_versions)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(case_ids)
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Client advisor change ok:" in m for m in logs)
    assert any("Malformed JSON no partial write ok:" in m for m in logs)


@respx.mock
async def test_holding_alternating_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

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
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "holding_alternating"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    assert any(
        event["type"] == "log" and "Holding alternating ok:" in event["payload"]["message"]
        for event in events
    )


@respx.mock
async def test_holding_snapshot_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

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
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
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
async def test_view_golden_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import date, datetime, timedelta

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import ViewHoldingRow

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-view", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    view_case_ids = {
        "view_snapshot_matches_feed",
        "view_no_cross_feed_security_blowup",
        "view_as_of_date_isolation",
        "view_three_day_holding_changes",
        "view_multi_account_grouping",
        "view_after_sell_and_readd",
        "view_empty_holdings_day",
    }

    async def immediate_stager(*_args, **kwargs) -> StagerSnapshot:
        n = int(kwargs.get("expected_files") or 1)
        return StagerSnapshot(
            n,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.1),
        )

    async def immediate_holdings(*_args, **kwargs):
        return set(kwargs.get("expected_current_cusips") or set())

    async def immediate_view(*_args, **kwargs):
        keys = kwargs.get("expected_keys") or set()
        as_of = kwargs.get("as_of_date") or "2026-08-02"
        as_of_date = as_of if isinstance(as_of, date) else date.fromisoformat(str(as_of))
        quantities = kwargs.get("expected_quantities") or {}
        rows = []
        for account_id, cusip in sorted(keys):
            account_offset = int(str(account_id).rsplit("-", 1)[-1])
            rows.append(
                ViewHoldingRow(
                    client_id=kwargs["client_id"],
                    as_of_date=as_of_date,
                    account_id=account_id,
                    cusip=cusip,
                    quantity=float(quantities.get((account_id, cusip), 1.0)),
                    cash_balance=1000.0 + account_offset * 25.0,
                    market_value=100.0,
                )
            )
        return rows

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_view_holdings", immediate_view)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in view_case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(view_case_ids)
    assert done["payload"]["summary"]["failed"] == 0
    log_messages = [event["payload"]["message"] for event in events if event["type"] == "log"]
    assert any("View snapshot matches feed ok:" in m for m in log_messages)
    assert any("View no cross-feed security blowup ok:" in m for m in log_messages)
    assert any("View as-of isolation ok:" in m for m in log_messages)
    assert any("View three-day holding changes ok:" in m for m in log_messages)
    assert any("View multi-account grouping ok:" in m for m in log_messages)
    assert any("View after sell and re-add ok:" in m for m in log_messages)
    assert any("View empty holdings day ok:" in m for m in log_messages)


@respx.mock
async def test_account_status_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import CurrentAccount

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-status", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    status_case_ids = {"account_status_lifecycle", "account_status_aliases"}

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs["status"],
            version_number=int(kwargs.get("min_version") or 1),
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in status_case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(status_case_ids)
    log_messages = [event["payload"]["message"] for event in events if event["type"] == "log"]
    assert any("Account status lifecycle ok:" in m for m in log_messages)
    assert any("Account status aliases ok:" in m for m in log_messages)


@respx.mock
async def test_high_priority_integrity_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import FeedDlqRow, StagerSnapshot
    from app.evals.portfolio_probe import (
        CurrentAccount,
        CurrentSecurityRow,
        EntityVersion,
    )

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-hi", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    case_ids = {
        "total_value_rejected",
        "future_last_updated_dlq",
        "closed_with_holdings_dlq",
        "unknown_account_status_dlq",
        "account_balances_update",
        "security_cusip_identity",
        "holding_cross_account_isolation",
    }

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs.get("status") or "ACTIVE",
            version_number=int(kwargs.get("min_version") or 1),
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    async def immediate_dlq(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=1,
            client_id=kwargs["client_id"],
            error_code=kwargs["error_code"],
            detail="total_value mismatch",
            absolute_path="/x",
        )

    async def no_account(*_args, **_kwargs):
        return None

    async def immediate_security(*_args, **kwargs) -> CurrentSecurityRow:
        ticker = kwargs.get("ticker") or "REBRAND"
        # Ticker change allocates a new security_id (cusip+ticker identity).
        security_id = 8 if ticker == "REBRAND" else 7
        return CurrentSecurityRow(
            security_id=security_id,
            cusip=kwargs["cusip"],
            ticker=ticker,
            description=kwargs.get("description") or "Rebranded",
            version_number=int(kwargs.get("min_version") or 1),
        )

    async def account_versions(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(2, 1)

    async def holding_versions(*_args, **kwargs) -> EntityVersion:
        account_id = kwargs.get("account_id") or ""
        if str(account_id).endswith("-0"):
            return EntityVersion(0, 1)
        return EntityVersion(1, 0)

    async def current_holding(*_args, **kwargs):
        from app.evals.portfolio_probe import CurrentHoldingRow
        from app.feed_generator import CASH_CUSIP

        qty = 2500.0 if kwargs.get("cusip") == CASH_CUSIP else 25.0
        return CurrentHoldingRow(
            account_id=kwargs["account_id"],
            cusip=kwargs["cusip"],
            quantity=qty,
            market_value=qty if kwargs.get("cusip") == CASH_CUSIP else 100.0,
            version_number=1,
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq", immediate_dlq)
    monkeypatch.setattr("app.evals.cases.fetch_current_account", no_account)
    monkeypatch.setattr("app.evals.cases.wait_for_current_security", immediate_security)
    monkeypatch.setattr("app.evals.cases.fetch_account_version", account_versions)
    monkeypatch.setattr("app.evals.cases.fetch_holding_version", holding_versions)
    monkeypatch.setattr("app.evals.cases.fetch_current_holding", current_holding)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(case_ids)
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Total value rejected ok:" in m for m in logs)
    assert any("Future last_updated DLQ ok:" in m for m in logs)
    assert any("CLOSED with holdings DLQ ok:" in m for m in logs)
    assert any("Unknown account status DLQ ok:" in m for m in logs)
    assert any("Account balances update ok:" in m for m in logs)
    assert any("Security CUSIP+ticker identity ok:" in m for m in logs)
    assert any("Holding cross-account isolation ok:" in m for m in logs)


@respx.mock
async def test_account_immutable_and_field_dlq_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import FeedDlqRow, StagerSnapshot
    from app.evals.portfolio_probe import CurrentAccount, EntityVersion

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-dlq-extra", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    case_ids = {
        "account_opened_date_immutable_dlq",
        "account_type_immutable_dlq",
        "account_custodian_immutable_dlq",
        "account_client_id_immutable_dlq",
        "missing_field_dlq",
        "type_mismatch_dlq",
        "client_id_mismatch_dlq",
    }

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs.get("status") or "ACTIVE",
            version_number=1,
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    async def immediate_dlq(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=42,
            client_id=kwargs["client_id"],
            error_code=kwargs["error_code"],
            detail=kwargs["error_code"],
            absolute_path="/x",
        )

    async def no_account(*_args, **_kwargs):
        return None

    async def account_versions(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(1, 0)

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq", immediate_dlq)
    monkeypatch.setattr("app.evals.cases.fetch_current_account", no_account)
    monkeypatch.setattr("app.evals.cases.fetch_account_version", account_versions)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(case_ids)
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Opened-date immutable DLQ ok:" in m for m in logs)
    assert any("Account-type immutable DLQ ok:" in m for m in logs)
    assert any("Custodian immutable DLQ ok:" in m for m in logs)
    assert any("Account client_id immutable DLQ ok:" in m for m in logs)
    assert any("Missing field DLQ ok:" in m for m in logs)
    assert any("Type mismatch DLQ ok:" in m for m in logs)
    assert any("Client-id mismatch DLQ ok:" in m for m in logs)


@respx.mock
async def test_type_mismatch_dlq_repair_resubmit_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import FeedDlqRow, StagerSnapshot
    from app.evals.portfolio_probe import CurrentAccount

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-type-repair", "status": "accepted", "message": None}
        )
    )
    respx.put("http://ops-console:8085/api/dlq/7").mock(
        return_value=httpx.Response(
            200,
            json={
                "entry": {"dlqId": 7, "status": "REPAIRED", "versionNumber": 2},
                "versions": [],
            },
        )
    )
    respx.post("http://ops-console:8085/api/dlq/resubmit").mock(
        return_value=httpx.Response(
            200,
            json={
                "eventId": "evt-resubmit",
                "zipFileName": "resubmit.zip",
                "absolutePath": "/farther-feed/landing/resubmit.zip",
                "entries": [{"dlqId": 7, "status": "RESUBMITTED"}],
            },
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs.get("status") or "ACTIVE",
            version_number=1,
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    async def immediate_dlq(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            id=42,
            dlq_id=7,
            client_id=kwargs["client_id"],
            error_code=kwargs["error_code"],
            detail=kwargs["error_code"],
            absolute_path="/x",
            status="NEW",
        )

    async def immediate_live_status(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            id=43,
            dlq_id=kwargs["dlq_id"],
            client_id="CLT-x",
            error_code="TYPE_MISMATCH",
            detail="ok",
            absolute_path="/x",
            status=kwargs["status"],
        )

    async def no_account(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq", immediate_dlq)
    monkeypatch.setattr("app.evals.cases.wait_for_live_dlq_status", immediate_live_status)
    monkeypatch.setattr("app.evals.cases.fetch_current_account", no_account)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_console_base_url="http://ops-console:8085",
        cases=[
            case for case in GOLDEN_CASES if case.case_id == "type_mismatch_dlq_repair_resubmit"
        ],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Type-mismatch repair/resubmit ok:" in m for m in logs)


@respx.mock
async def test_partial_account_feed_dlq_case_passes(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import FeedDlqRow, StagerSnapshot
    from app.evals.portfolio_probe import CurrentAccount

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-partial-dlq", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs.get("status") or "ACTIVE",
            version_number=int(kwargs.get("min_version") or 1),
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    async def keep_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs.get("account_id") or "ACC-x-0-1",
            status="ACTIVE",
            version_number=1,
            as_of_date="2026-08-02",
        )

    async def immediate_dlq(*_args, **kwargs) -> FeedDlqRow:
        return FeedDlqRow(
            dlq_id=7,
            id=77,
            client_id=kwargs["client_id"],
            error_code=kwargs["error_code"],
            detail=kwargs["error_code"],
            absolute_path="/x",
        )

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)
    monkeypatch.setattr("app.evals.cases.fetch_current_account", keep_account)
    monkeypatch.setattr("app.evals.cases.wait_for_feed_dlq", immediate_dlq)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "partial_account_feed_dlq"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Partial account feed DLQ ok:" in m for m in logs)


@respx.mock
async def test_partial_feed_and_integrity_cases_pass(tmp_path: Path, monkeypatch) -> None:
    from datetime import datetime, timedelta

    from app.evals.ops_probe import StagerSnapshot
    from app.evals.portfolio_probe import (
        CurrentAccount,
        CurrentHoldingRow,
        EntityVersion,
    )

    respx.get("http://ingest-api:8080/actuator/health").mock(
        return_value=httpx.Response(200, json={"status": "UP"})
    )
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-integrity", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)
    case_ids = {
        "duplicate_holding_cusip_in_account",
        "at_most_one_current_row",
    }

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

    async def immediate_account(*_args, **kwargs) -> CurrentAccount:
        return CurrentAccount(
            account_id=kwargs["account_id"],
            status=kwargs.get("status") or "ACTIVE",
            version_number=int(kwargs.get("min_version") or 1),
            as_of_date=str(kwargs.get("as_of_date") or "2026-08-02"),
        )

    async def immediate_client(*_args, **kwargs):
        from app.evals.portfolio_probe import CurrentClient

        return CurrentClient(
            client_id=kwargs["client_id"],
            first_name=kwargs.get("first_name") or "Snapshot",
            last_name=kwargs.get("last_name") or "Client",
            email=kwargs.get("email") or "x@example.com",
            advisor_id="ADV-x",
            version_number=int(kwargs.get("min_version") or 1),
        )

    async def account_versions(*_args, **_kwargs) -> EntityVersion:
        return EntityVersion(1, 0)

    async def holding_versions(*_args, **_kwargs) -> EntityVersion:
        # Same-feed last-wins keeps a single v1 row; multi-day cases still accept v2+.
        return EntityVersion(1, 0)

    async def current_holding(*_args, **kwargs) -> CurrentHoldingRow:
        return CurrentHoldingRow(
            account_id=kwargs["account_id"],
            cusip=kwargs["cusip"],
            quantity=25.0,
            market_value=100.0,
            version_number=1,
        )

    async def no_dupes(*_args, **_kwargs) -> list[str]:
        return []

    monkeypatch.setattr("app.evals.cases.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.evals.cases.wait_for_account_holdings", immediate_holdings)
    monkeypatch.setattr("app.evals.cases.wait_for_current_account", immediate_account)
    monkeypatch.setattr("app.evals.cases.wait_for_current_client", immediate_client)
    monkeypatch.setattr("app.evals.cases.fetch_account_version", account_versions)
    monkeypatch.setattr("app.evals.cases.fetch_holding_version", holding_versions)
    monkeypatch.setattr("app.evals.cases.fetch_current_holding", current_holding)
    monkeypatch.setattr("app.evals.cases.fetch_duplicate_current_keys", no_dupes)

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id in case_ids],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == len(case_ids)
    logs = [e["payload"]["message"] for e in events if e["type"] == "log"]
    assert any("Duplicate holding CUSIP ok:" in m for m in logs)
    assert any("At-most-one current row ok:" in m for m in logs)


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

    from datetime import datetime, timedelta

    from app.evals.ops_probe import StagerSnapshot

    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=UTC)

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
        ops_database_url="postgresql://farther:farther@postgres:5432/farther",
        cases=[case for case in GOLDEN_CASES if case.case_id == "pipeline_e2e"],
    )
    events = await _collect(runner)
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 1
    log_messages = [event["payload"]["message"] for event in events if event["type"] == "log"]
    assert any("E2E stage generate:" in message for message in log_messages)
    assert any("E2E stage webhook:" in message for message in log_messages)
    assert any(
        "E2E stage stager:" in message and "claim=" in message and "process=" in message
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
