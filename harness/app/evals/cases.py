from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable
from uuid import uuid4

import httpx

from app.checksum import sha256_file
from app.evals.ops_probe import derive_ops_database_url, wait_for_stager
from app.evals.portfolio_probe import wait_for_portfolio
from app.feed_generator import generate_zip, new_run_id
from app.webhook_client import post_feed_arrived

LogFn = Callable[[str], Awaitable[None]]


class EvalSkipped(Exception):
    """Raised when a case cannot run in the current environment."""


@dataclass(frozen=True)
class EvalCaseContext:
    access_token: str
    ingest_api_base_url: str
    output_dir: Path
    http_client: httpx.AsyncClient
    log: LogFn
    portfolio_database_url: str | None = None
    ops_database_url: str | None = None


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    name: str
    description: str
    run: Callable[[EvalCaseContext], Awaitable[None]]


async def _checksum_match(ctx: EvalCaseContext) -> None:
    await ctx.log("Generating zip for checksum match case (N=2)")
    generated = generate_zip(2, ctx.output_dir / "evals" / "checksum_match")
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
    )
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")

    if response.status_code != 202:
        raise AssertionError(f"Expected HTTP 202, got {response.status_code}")
    body = response.json()
    if body.get("status") != "accepted":
        raise AssertionError(f"Expected status=accepted, got {body}")


async def _checksum_mismatch(ctx: EvalCaseContext) -> None:
    await ctx.log("Generating zip for checksum mismatch case (N=1)")
    generated = generate_zip(1, ctx.output_dir / "evals" / "checksum_mismatch")
    absolute_path = str(generated.zip_path.resolve())
    real_checksum = sha256_file(generated.zip_path)
    bogus_checksum = "0" * 64
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Real SHA-256={real_checksum}")
    await ctx.log(f"Sending mismatched checksum={bogus_checksum}")

    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        bogus_checksum,
        client=ctx.http_client,
    )
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")

    if response.status_code != 422:
        raise AssertionError(f"Expected HTTP 422, got {response.status_code}")
    body = response.json()
    if body.get("status") != "rejected":
        raise AssertionError(f"Expected status=rejected, got {body}")
    message = body.get("message") or ""
    if "Checksum mismatch" not in message:
        raise AssertionError(f"Expected checksum mismatch message, got {body}")


async def _file_missing(ctx: EvalCaseContext) -> None:
    """Exercise missing-file invalid input: notify without creating the zip."""
    absolute_path = str(
        (ctx.output_dir / "evals" / "file_missing" / f"missing-{uuid4().hex}.zip").resolve()
    )
    bogus_checksum = "a" * 64
    await ctx.log(f"Calling webhook for non-existent file {absolute_path}")

    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        bogus_checksum,
        client=ctx.http_client,
    )
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")

    if response.status_code != 400:
        raise AssertionError(f"Expected HTTP 400, got {response.status_code}")
    body = response.json()
    if body.get("status") != "rejected":
        raise AssertionError(f"Expected status=rejected, got {body}")
    message = body.get("message") or ""
    if "Feed file not found" not in message:
        raise AssertionError(f"Expected missing-file message, got {body}")


async def _unsupported_checksum_algorithm(ctx: EvalCaseContext) -> None:
    """Exercise bean-validation rejection for an unknown checksum algorithm."""
    absolute_path = str(
        (ctx.output_dir / "evals" / "unsupported_algo" / f"algo-{uuid4().hex}.zip").resolve()
    )
    await ctx.log("Calling webhook with unsupported checksum_algorithm=MD5")

    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        "a" * 64,
        client=ctx.http_client,
        checksum_algorithm="MD5",
    )
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")

    if response.status_code != 400:
        raise AssertionError(f"Expected HTTP 400, got {response.status_code}")
    body = response.json()
    if body.get("status") != "rejected":
        raise AssertionError(f"Expected status=rejected, got {body}")
    message = body.get("message") or ""
    if "MD5" not in message:
        raise AssertionError(f"Expected message to mention MD5, got {body}")
    if "Accepted values: SHA-256" not in message:
        raise AssertionError(f"Expected accepted-values guidance, got {body}")


async def _pipeline_e2e(ctx: EvalCaseContext) -> None:
    """Zip → ingest webhook → stager → Kafka/etl → current rows in portfolio.*."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = ctx.ops_database_url
    if not ops_database_url:
        try:
            ops_database_url = derive_ops_database_url(ctx.portfolio_database_url)
        except ValueError as exc:
            raise EvalSkipped(str(exc)) from exc

    started = time.perf_counter()
    run_id = new_run_id()
    await ctx.log(
        f"E2E start: generating unique zip (N=1) run_id={run_id} for portfolio pipeline"
    )
    t0 = time.perf_counter()
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "pipeline_e2e", run_id=run_id
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    expected = generated.payloads[0]
    client_id = expected["client_id"]
    advisor_id = expected["advisor_id"]
    account_ids = [account["account_id"] for account in expected["accounts"]]
    cusips = [
        holding["cusip"]
        for account in expected["accounts"]
        for holding in account["holdings"]
    ]
    expected_holdings = len(cusips)
    expected_files = len(generated.payloads)
    generate_s = time.perf_counter() - t0
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(
        f"Expecting NEW portfolio load for client_id={client_id} "
        f"advisor_id={advisor_id} accounts={account_ids} cusips={cusips}"
    )
    await ctx.log(f"Computed SHA-256={checksum}")
    await ctx.log(f"E2E stage generate: {generate_s:.2f}s")

    t0 = time.perf_counter()
    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
    )
    webhook_s = time.perf_counter() - t0
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")
    await ctx.log(f"E2E stage webhook: {webhook_s:.2f}s")

    if response.status_code != 202:
        raise AssertionError(f"Expected HTTP 202, got {response.status_code}")
    body = response.json()
    if body.get("status") != "accepted":
        raise AssertionError(f"Expected status=accepted, got {body}")
    event_id = body.get("event_id")
    if not event_id:
        raise AssertionError(f"Expected event_id in webhook response, got {body}")

    await ctx.log(
        "Polling farther_ops for stager claim/process timestamps "
        f"(event_id={event_id})..."
    )
    stager_snap = await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=client_id,
        expected_files=expected_files,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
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
    await ctx.log(
        f"E2E stage stager: {stager_s:.2f}s "
        f"(claim={claim_s:.2f}s process={process_s:.2f}s) "
        f"feed_files={stager_snap.feed_files}"
    )

    await ctx.log(
        "Polling farther.portfolio.* for this run's advisor/client/account/"
        "holding/security rows..."
    )
    t0 = time.perf_counter()
    snapshot = await wait_for_portfolio(
        ctx.portfolio_database_url,
        client_id=client_id,
        advisor_id=advisor_id,
        account_ids=account_ids,
        cusips=cusips,
        expected_accounts=len(account_ids),
        expected_holdings=expected_holdings,
        expected_securities=len(set(cusips)),
        timeout_s=120.0,
        poll_s=1.0,
        log=ctx.log,
    )
    portfolio_s = time.perf_counter() - t0
    await ctx.log(
        f"E2E stage portfolio: {portfolio_s:.2f}s "
        f"(kafka → etl → portfolio.*) "
        f"advisor={snapshot.advisors} client={snapshot.clients} "
        f"accounts={snapshot.accounts} holdings={snapshot.holdings} "
        f"securities={snapshot.securities}"
    )

    total_s = time.perf_counter() - started
    await ctx.log(
        f"E2E duration: {total_s:.2f}s "
        f"(generate={generate_s:.2f}s webhook={webhook_s:.2f}s "
        f"stager={stager_s:.2f}s [claim={claim_s:.2f}s process={process_s:.2f}s] "
        f"portfolio={portfolio_s:.2f}s) for {client_id}"
    )


GOLDEN_CASES: list[EvalCase] = [
    EvalCase(
        case_id="checksum_match",
        name="Checksum match accepts feed",
        description="Valid zip + matching SHA-256 must return 202 accepted.",
        run=_checksum_match,
    ),
    EvalCase(
        case_id="checksum_mismatch",
        name="Checksum mismatch rejects feed",
        description="Valid zip + incorrect SHA-256 must return 422 rejected.",
        run=_checksum_mismatch,
    ),
    EvalCase(
        case_id="file_missing",
        name="Missing file rejects feed",
        description="Webhook for a non-existent absolute_path must return 400 rejected.",
        run=_file_missing,
    ),
    EvalCase(
        case_id="unsupported_checksum_algorithm",
        name="Unsupported checksum algorithm rejects feed",
        description="Unknown checksum_algorithm (e.g. MD5) must return 400 with accepted values.",
        run=_unsupported_checksum_algorithm,
    ),
    EvalCase(
        case_id="pipeline_e2e",
        name="End-to-end feed reaches portfolio schema",
        description=(
            "Generate a unique advisor/client/account/security/holding feed, "
            "POST webhook metadata, wait for stager feed_file rows, then poll "
            "portfolio.* until those exact current rows appear; log per-stage "
            "and total E2E duration."
        ),
        run=_pipeline_e2e,
    ),
]
