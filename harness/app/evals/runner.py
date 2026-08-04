from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.evals.cases import GOLDEN_CASES, EvalCase, EvalCaseContext, EvalSkipped
from app.evals.models import EvalCaseResult, EvalEvent, EvalSummary

_RUN_LOCK = asyncio.Lock()


class EvalRunner:
    def __init__(
        self,
        *,
        access_token: str,
        ingest_api_base_url: str,
        output_dir: Path,
        portfolio_database_url: str | None = None,
        ops_database_url: str | None = None,
        ops_console_base_url: str | None = None,
        cases: list[EvalCase] | None = None,
    ) -> None:
        self._access_token = access_token
        self._ingest_api_base_url = ingest_api_base_url
        self._output_dir = output_dir
        self._portfolio_database_url = portfolio_database_url
        self._ops_database_url = ops_database_url
        self._ops_console_base_url = ops_console_base_url
        self._cases = cases or list(GOLDEN_CASES)

    async def run(self) -> AsyncIterator[EvalEvent]:
        if _RUN_LOCK.locked():
            yield EvalEvent(
                type="log",
                payload={"message": "An evaluation run is already in progress."},
            )
            yield EvalEvent(type="done", payload={"busy": True})
            return

        async with _RUN_LOCK:
            async for event in self._execute():
                yield event

    async def _execute(self) -> AsyncIterator[EvalEvent]:
        results = [
            EvalCaseResult(case_id=case.case_id, name=case.name, status="pending")
            for case in self._cases
        ]
        yield EvalEvent(
            type="suite_started",
            payload={
                "total": len(self._cases),
                "cases": [result.to_dict() for result in results],
                "summary": self._summary(results).to_dict(),
            },
        )
        yield EvalEvent(
            type="log",
            payload={"message": f"Starting golden eval suite ({len(self._cases)} cases)"},
        )

        async with httpx.AsyncClient(timeout=30.0) as http_client:
            healthy = await self._ingest_healthy(http_client)
            if not healthy:
                for result in results:
                    result.status = "skipped"
                    result.detail = "ingest-api health check failed"
                    result.finished_at = _utc_now()
                    yield EvalEvent(type="case_result", payload=result.to_dict())
                    yield EvalEvent(
                        type="log",
                        payload={"message": f"SKIPPED {result.case_id}: ingest-api unavailable"},
                    )
                summary = self._summary(results)
                yield EvalEvent(type="summary", payload=summary.to_dict())
                yield EvalEvent(type="done", payload={"summary": summary.to_dict()})
                return

            for index, case in enumerate(self._cases):
                result = results[index]
                result.status = "running"
                result.started_at = _utc_now()
                yield EvalEvent(type="case_result", payload=result.to_dict())
                yield EvalEvent(type="summary", payload=self._summary(results).to_dict())
                yield EvalEvent(
                    type="log",
                    payload={"message": f"RUNNING {case.case_id}: {case.name}"},
                )

                event_queue: asyncio.Queue[EvalEvent | None] = asyncio.Queue()

                async def capture_log(
                    message: str, queue: asyncio.Queue[EvalEvent | None] = event_queue
                ) -> None:
                    await queue.put(EvalEvent(type="log", payload={"message": message}))

                ctx = EvalCaseContext(
                    access_token=self._access_token,
                    ingest_api_base_url=self._ingest_api_base_url,
                    output_dir=self._output_dir,
                    http_client=http_client,
                    log=capture_log,
                    portfolio_database_url=self._portfolio_database_url,
                    ops_database_url=self._ops_database_url,
                    ops_console_base_url=self._ops_console_base_url,
                )

                case_task = asyncio.create_task(self._run_case(case, ctx, result, event_queue))
                while True:
                    item = await event_queue.get()
                    if item is None:
                        break
                    yield item
                await case_task

                yield EvalEvent(type="case_result", payload=result.to_dict())
                yield EvalEvent(type="summary", payload=self._summary(results).to_dict())

        summary = self._summary(results)
        yield EvalEvent(
            type="log",
            payload={
                "message": (
                    "Suite complete: "
                    f"passed={summary.passed} failed={summary.failed} skipped={summary.skipped}"
                )
            },
        )
        yield EvalEvent(type="done", payload={"summary": summary.to_dict()})

    async def _run_case(
        self,
        case: EvalCase,
        ctx: EvalCaseContext,
        result: EvalCaseResult,
        event_queue: asyncio.Queue[EvalEvent | None],
    ) -> None:
        try:
            await case.run(ctx)
            result.status = "passed"
            result.detail = "assertions passed"
            await event_queue.put(
                EvalEvent(type="log", payload={"message": f"PASSED {case.case_id}"})
            )
        except EvalSkipped as exc:
            result.status = "skipped"
            result.detail = str(exc)
            await event_queue.put(
                EvalEvent(type="log", payload={"message": f"SKIPPED {case.case_id}: {exc}"})
            )
        except Exception as exc:
            result.status = "failed"
            result.detail = str(exc)
            await event_queue.put(
                EvalEvent(type="log", payload={"message": f"FAILED {case.case_id}: {exc}"})
            )
        finally:
            result.finished_at = _utc_now()
            await event_queue.put(None)

    async def _ingest_healthy(self, client: httpx.AsyncClient) -> bool:
        url = f"{self._ingest_api_base_url.rstrip('/')}/actuator/health"
        try:
            response = await client.get(url)
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    @staticmethod
    def _summary(results: list[EvalCaseResult]) -> EvalSummary:
        summary = EvalSummary(total=len(results))
        for result in results:
            if result.status == "passed":
                summary.passed += 1
            elif result.status == "failed":
                summary.failed += 1
            elif result.status == "skipped":
                summary.skipped += 1
            elif result.status == "running":
                summary.running += 1
            else:
                summary.pending += 1
        return summary


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
