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

    def webhook_response(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.content.decode("utf-8"))
        path = payload["feed"]["absolute_path"]
        checksum = payload["feed"]["checksum"]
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
        if checksum == "0" * 64:
            return httpx.Response(
                422,
                json={
                    "event_id": payload["event_id"],
                    "status": "rejected",
                    "message": "Checksum mismatch: expected=... computed=...",
                },
            )
        return httpx.Response(
            202,
            json={"event_id": payload["event_id"], "status": "accepted", "message": None},
        )

    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        side_effect=webhook_response
    )

    runner = EvalRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
    )
    events = await _collect(runner)
    types = [event["type"] for event in events]
    assert "suite_started" in types
    assert "done" in types
    done = next(event for event in events if event["type"] == "done")
    assert done["payload"]["summary"]["passed"] == 4
    assert done["payload"]["summary"]["failed"] == 0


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
    }
