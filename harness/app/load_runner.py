from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import httpx

from app.checksum import sha256_file
from app.evals.models import EvalEvent
from app.evals.ops_probe import derive_ops_database_url, wait_for_stager
from app.evals.portfolio_probe import wait_for_run_portfolio
from app.evals.runner import _RUN_LOCK
from app.feed_generator import generate_zip, new_run_id
from app.webhook_client import post_feed_arrived

LogFn = Callable[[str], Awaitable[None]]


def _scaled_timeout_s(
    client_count: int, *, base_s: float, per_client_s: float, cap_s: float
) -> float:
    return min(cap_s, max(base_s, client_count * per_client_s))


class LoadTestRunner:
    """Generate a unique N-client zip, webhook it, and time stager + portfolio load."""

    def __init__(
        self,
        *,
        access_token: str,
        ingest_api_base_url: str,
        output_dir: Path,
        portfolio_database_url: str,
        ops_database_url: str | None = None,
        client_count: int,
    ) -> None:
        if client_count < 1 or client_count > 10_000:
            raise ValueError("client_count must be between 1 and 10000")
        self._access_token = access_token
        self._ingest_api_base_url = ingest_api_base_url
        self._output_dir = output_dir
        self._portfolio_database_url = portfolio_database_url
        self._ops_database_url = ops_database_url or derive_ops_database_url(
            portfolio_database_url
        )
        self._client_count = client_count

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
            await log(f"LOAD FAILED: {exc}")
            await event_queue.put(
                EvalEvent(type="done", payload={"ok": False, "error": str(exc)})
            )
        finally:
            await event_queue.put(None)

    async def _run_pipeline(self, http_client: httpx.AsyncClient, log: LogFn) -> None:
        n = self._client_count
        started = time.perf_counter()
        run_id = new_run_id()
        await log(f"Load start: generating unique zip N={n} run_id={run_id}")

        t0 = time.perf_counter()
        generated = generate_zip(
            n,
            self._output_dir / "load" / run_id,
            run_id=run_id,
        )
        absolute_path = str(generated.zip_path.resolve())
        checksum = sha256_file(generated.zip_path)
        generate_s = time.perf_counter() - t0
        await log(f"Created {absolute_path}")
        await log(f"Computed SHA-256={checksum}")
        await log(f"Load stage generate: {generate_s:.2f}s")

        t0 = time.perf_counter()
        response = await post_feed_arrived(
            self._ingest_api_base_url,
            self._access_token,
            absolute_path,
            checksum,
            client=http_client,
        )
        webhook_s = time.perf_counter() - t0
        await log(f"Webhook HTTP {response.status_code}: {response.text}")
        await log(f"Load stage webhook: {webhook_s:.2f}s")
        if response.status_code != 202:
            raise AssertionError(f"Expected HTTP 202, got {response.status_code}")
        body = response.json()
        if body.get("status") != "accepted":
            raise AssertionError(f"Expected status=accepted, got {body}")
        event_id = body.get("event_id")
        if not event_id:
            raise AssertionError(f"Expected event_id in webhook response, got {body}")

        stager_timeout = _scaled_timeout_s(n, base_s=120.0, per_client_s=0.25, cap_s=1800.0)
        await log(
            "Polling farther_ops for stager claim/process "
            f"(event_id={event_id}, expected_files={n}, timeout={stager_timeout:.0f}s)..."
        )
        stager_snap = await wait_for_stager(
            self._ops_database_url,
            event_id=event_id,
            client_id=None,
            expected_files=n,
            timeout_s=stager_timeout,
            poll_s=0.5,
            log=log,
        )
        claim_s = stager_snap.claim_s
        process_s = stager_snap.process_s
        stager_s = stager_snap.stager_s
        if claim_s is None or process_s is None or stager_s is None:
            raise AssertionError(
                "Stager timestamps incomplete after wait: "
                f"recorded_at={stager_snap.recorded_at} "
                f"claimed_at={stager_snap.claimed_at} "
                f"processed_at={stager_snap.processed_at}"
            )
        await log(
            f"Load stage stager: {stager_s:.2f}s "
            f"(claim={claim_s:.2f}s process={process_s:.2f}s) "
            f"feed_files={stager_snap.feed_files}"
        )

        portfolio_timeout = _scaled_timeout_s(
            n, base_s=180.0, per_client_s=0.75, cap_s=3600.0
        )
        await log(
            "Polling farther.portfolio.* for all clients in this run "
            f"(run_id={run_id}, N={n}, timeout={portfolio_timeout:.0f}s)..."
        )
        t0 = time.perf_counter()
        snapshot = await wait_for_run_portfolio(
            self._portfolio_database_url,
            run_id=run_id,
            expected_clients=n,
            timeout_s=portfolio_timeout,
            poll_s=1.0,
            log=log,
        )
        portfolio_s = time.perf_counter() - t0
        await log(
            f"Load stage portfolio: {portfolio_s:.2f}s "
            f"(kafka → etl → portfolio.*) "
            f"advisor={snapshot.advisors} client={snapshot.clients} "
            f"accounts={snapshot.accounts} holdings={snapshot.holdings} "
            f"securities={snapshot.securities}"
        )

        total_s = time.perf_counter() - started
        await log(
            f"Load duration: {total_s:.2f}s "
            f"(generate={generate_s:.2f}s webhook={webhook_s:.2f}s "
            f"stager={stager_s:.2f}s [claim={claim_s:.2f}s process={process_s:.2f}s] "
            f"portfolio={portfolio_s:.2f}s) for N={n} run_id={run_id}"
        )
