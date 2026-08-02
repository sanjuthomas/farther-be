from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.checksum import sha256_file
from app.evals.models import EvalEvent
from app.evals.ops_probe import derive_ops_database_url, wait_for_stager
from app.evals.portfolio_probe import wait_for_run_portfolio
from app.evals.runner import _RUN_LOCK
from app.feed_generator import generate_zip, new_run_id
from app.load_runner import _scaled_timeout_s
from app.webhook_client import post_feed_arrived

LogFn = Callable[[str], Awaitable[None]]

WEBHOOK_GAP_S = 0.1


@dataclass(frozen=True)
class _ZipJob:
    index: int
    run_id: str
    absolute_path: str
    checksum: str
    event_id: str | None = None


class StressTestRunner:
    """Burst-post N unique zips (each with M clients) ~100ms apart, then wait for pipeline."""

    def __init__(
        self,
        *,
        access_token: str,
        ingest_api_base_url: str,
        output_dir: Path,
        portfolio_database_url: str,
        ops_database_url: str | None = None,
        client_count: int,
        zip_count: int,
        webhook_gap_s: float = WEBHOOK_GAP_S,
    ) -> None:
        if client_count < 1 or client_count > 10_000:
            raise ValueError("client_count must be between 1 and 10000")
        if zip_count < 1 or zip_count > 50:
            raise ValueError("zip_count must be between 1 and 50")
        self._access_token = access_token
        self._ingest_api_base_url = ingest_api_base_url
        self._output_dir = output_dir
        self._portfolio_database_url = portfolio_database_url
        self._ops_database_url = ops_database_url or derive_ops_database_url(
            portfolio_database_url
        )
        self._client_count = client_count
        self._zip_count = zip_count
        self._webhook_gap_s = webhook_gap_s

    async def run(self) -> AsyncIterator[EvalEvent]:
        if _RUN_LOCK.locked():
            yield EvalEvent(
                type="log",
                payload={"message": "A harness run is already in progress."},
            )
            yield EvalEvent(type="done", payload={"busy": True})
            return

        async with _RUN_LOCK:
            event_queue: asyncio.Queue[EvalEvent | None] = asyncio.Queue()

            async def log(message: str) -> None:
                await event_queue.put(
                    EvalEvent(type="log", payload={"message": message})
                )

            task = asyncio.create_task(self._execute(log, event_queue))
            while True:
                item = await event_queue.get()
                if item is None:
                    break
                yield item
            await task

    async def _execute(
        self,
        log: LogFn,
        event_queue: asyncio.Queue[EvalEvent | None],
    ) -> None:
        try:
            async with httpx.AsyncClient(timeout=60.0) as http_client:
                await self._run_pipeline(http_client, log)
            await event_queue.put(EvalEvent(type="done", payload={"ok": True}))
        except Exception as exc:  # noqa: BLE001 - surface to SSE UI
            await log(f"STRESS FAILED: {exc}")
            await event_queue.put(
                EvalEvent(type="done", payload={"ok": False, "error": str(exc)})
            )
        finally:
            await event_queue.put(None)

    async def _run_pipeline(self, http_client: httpx.AsyncClient, log: LogFn) -> None:
        m = self._client_count
        n = self._zip_count
        total_clients = m * n
        started = time.perf_counter()
        await log(
            f"Stress start: zip_count={n} clients_per_zip={m} "
            f"total_clients={total_clients} webhook_gap={self._webhook_gap_s * 1000:.0f}ms"
        )

        t0 = time.perf_counter()
        jobs: list[_ZipJob] = []
        for index in range(1, n + 1):
            run_id = new_run_id()
            generated = generate_zip(
                m,
                self._output_dir / "stress" / run_id,
                run_id=run_id,
            )
            absolute_path = str(generated.zip_path.resolve())
            checksum = sha256_file(generated.zip_path)
            jobs.append(
                _ZipJob(
                    index=index,
                    run_id=run_id,
                    absolute_path=absolute_path,
                    checksum=checksum,
                )
            )
            await log(f"Generated zip {index}/{n}: {absolute_path} run_id={run_id}")
        generate_s = time.perf_counter() - t0
        await log(f"Stress stage generate: {generate_s:.2f}s ({n} zips)")

        posted: list[_ZipJob] = []
        t0 = time.perf_counter()
        for job in jobs:
            if posted:
                await asyncio.sleep(self._webhook_gap_s)
            response = await post_feed_arrived(
                self._ingest_api_base_url,
                self._access_token,
                job.absolute_path,
                job.checksum,
                client=http_client,
            )
            await log(
                f"Webhook zip {job.index}/{n} HTTP {response.status_code}: {response.text}"
            )
            if response.status_code != 202:
                raise AssertionError(
                    f"Zip {job.index}: expected HTTP 202, got {response.status_code}"
                )
            body = response.json()
            if body.get("status") != "accepted":
                raise AssertionError(f"Zip {job.index}: expected status=accepted, got {body}")
            event_id = body.get("event_id")
            if not event_id:
                raise AssertionError(
                    f"Zip {job.index}: expected event_id in webhook response, got {body}"
                )
            posted.append(
                _ZipJob(
                    index=job.index,
                    run_id=job.run_id,
                    absolute_path=job.absolute_path,
                    checksum=job.checksum,
                    event_id=event_id,
                )
            )
        webhook_s = time.perf_counter() - t0
        await log(
            f"Stress stage webhook burst: {webhook_s:.2f}s "
            f"({n} posts, gap={self._webhook_gap_s * 1000:.0f}ms)"
        )

        stager_timeout = _scaled_timeout_s(
            total_clients, base_s=120.0, per_client_s=0.25, cap_s=3600.0
        )
        await log(
            "Polling farther_ops for stager claim/process on all zips "
            f"(timeout={stager_timeout:.0f}s)..."
        )
        t0 = time.perf_counter()
        claim_parts: list[float] = []
        process_parts: list[float] = []
        stager_parts: list[float] = []
        for job in posted:
            assert job.event_id is not None
            snap = await wait_for_stager(
                self._ops_database_url,
                event_id=job.event_id,
                client_id=None,
                expected_files=m,
                timeout_s=stager_timeout,
                poll_s=0.5,
                log=log,
            )
            if snap.claim_s is None or snap.process_s is None or snap.stager_s is None:
                raise AssertionError(
                    f"Zip {job.index} stager timestamps incomplete: "
                    f"recorded_at={snap.recorded_at} claimed_at={snap.claimed_at} "
                    f"processed_at={snap.processed_at}"
                )
            claim_parts.append(snap.claim_s)
            process_parts.append(snap.process_s)
            stager_parts.append(snap.stager_s)
            await log(
                f"Stager zip {job.index}/{n}: {snap.stager_s:.2f}s "
                f"(claim={snap.claim_s:.2f}s process={snap.process_s:.2f}s) "
                f"feed_files={snap.feed_files} event_id={job.event_id}"
            )
        stager_wall_s = time.perf_counter() - t0
        await log(
            f"Stress stage stager: wall={stager_wall_s:.2f}s "
            f"max_per_zip={max(stager_parts):.2f}s "
            f"max_claim={max(claim_parts):.2f}s max_process={max(process_parts):.2f}s"
        )

        portfolio_timeout = _scaled_timeout_s(
            total_clients, base_s=180.0, per_client_s=0.75, cap_s=7200.0
        )
        await log(
            "Polling farther.portfolio.* for all stress run_ids "
            f"(total_clients={total_clients}, timeout={portfolio_timeout:.0f}s)..."
        )
        t0 = time.perf_counter()
        for job in posted:
            snapshot = await wait_for_run_portfolio(
                self._portfolio_database_url,
                run_id=job.run_id,
                expected_clients=m,
                timeout_s=portfolio_timeout,
                poll_s=1.0,
                log=log,
            )
            await log(
                f"Portfolio zip {job.index}/{n}: run_id={job.run_id} "
                f"advisor={snapshot.advisors} client={snapshot.clients} "
                f"accounts={snapshot.accounts} holdings={snapshot.holdings} "
                f"securities={snapshot.securities}"
            )
        portfolio_s = time.perf_counter() - t0
        await log(f"Stress stage portfolio: {portfolio_s:.2f}s (all {n} zips)")

        total_s = time.perf_counter() - started
        await log(
            f"Stress duration: {total_s:.2f}s "
            f"(generate={generate_s:.2f}s webhook={webhook_s:.2f}s "
            f"stager_wall={stager_wall_s:.2f}s portfolio={portfolio_s:.2f}s) "
            f"for zip_count={n} clients_per_zip={m} total_clients={total_clients}"
        )
