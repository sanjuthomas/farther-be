from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx

from app.checksum import sha256_file
from app.evals.ops_probe import (
    count_feed_dlq_for_client,
    derive_ops_database_url,
    fetch_payload_applied,
    wait_for_feed_dlq,
    wait_for_feed_dlq_for_event,
    wait_for_feed_file_processed,
    wait_for_live_dlq_status,
    wait_for_stager,
    wait_for_webhook_failed,
)
from app.evals.portfolio_probe import (
    EntityVersion,
    PortfolioVersionSnapshot,
    fetch_account_version,
    fetch_current_account,
    fetch_current_holding,
    fetch_duplicate_current_keys,
    fetch_holding_version,
    fetch_portfolio_version_snapshot,
    wait_for_account_holdings,
    wait_for_current_account,
    wait_for_current_advisor,
    wait_for_current_client,
    wait_for_current_security,
    wait_for_portfolio,
    wait_for_portfolio_versions,
    wait_for_run_portfolio,
    wait_for_view_holdings,
)
from app.feed_generator import (
    CASH_CUSIP,
    build_holding_snapshot_payload,
    generate_zip,
    new_run_id,
    write_payload_zip,
    write_raw_client_zip,
)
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
    ops_console_base_url: str | None = None


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    name: str
    description: str
    run: Callable[[EvalCaseContext], Awaitable[None]]
    # "integration" = happy-path / portfolio checks; "dlq" = cases that expect ops.feed_dlq rows.
    section: str = "integration"
    # Orthogonal capability tags for UI (many labels per case; many cases per label).
    labels: tuple[str, ...] = ()


def _require_ops_database_url(ctx: EvalCaseContext) -> str:
    if ctx.ops_database_url:
        return ctx.ops_database_url
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL / OPS_DATABASE_URL not configured")
    try:
        return derive_ops_database_url(ctx.portfolio_database_url)
    except ValueError as exc:
        raise EvalSkipped(str(exc)) from exc


async def _post_accepted_webhook(
    ctx: EvalCaseContext,
    *,
    absolute_path: str,
    checksum: str,
) -> str:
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
    event_id = body.get("event_id")
    if not event_id:
        raise AssertionError(f"Expected event_id in webhook response, got {body}")
    return str(event_id)


async def _checksum_match(ctx: EvalCaseContext) -> None:
    await ctx.log("Generating zip for checksum match case (N=2)")
    # Unique run_id so accepted feed uses distinct CUSIPs (avoids parallel ETL
    # races on security_current_cusip_ticker_uq when N>1 shares templates).
    generated = generate_zip(
        2,
        ctx.output_dir / "evals" / "checksum_match",
        run_id=new_run_id(),
        now=_historic_feed_base(),
    )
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
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "checksum_mismatch", now=_historic_feed_base()
    )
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


async def _duplicate_absolute_path(ctx: EvalCaseContext) -> None:
    """Same landing zip path twice must fail unique absolute_path as 400 rejected."""
    await ctx.log("Generating zip for duplicate absolute_path case (N=1)")
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "duplicate_absolute_path", now=_historic_feed_base()
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    first = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
    )
    await ctx.log(f"First webhook HTTP {first.status_code}: {first.text}")
    if first.status_code != 202:
        raise AssertionError(f"Expected first POST HTTP 202, got {first.status_code}")
    first_body = first.json()
    if first_body.get("status") != "accepted":
        raise AssertionError(f"Expected first status=accepted, got {first_body}")

    await ctx.log("Posting same absolute_path again with a new event_id")
    second = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
    )
    await ctx.log(f"Second webhook HTTP {second.status_code}: {second.text}")
    if second.status_code != 400:
        raise AssertionError(f"Expected second POST HTTP 400, got {second.status_code}")
    body = second.json()
    if body.get("status") != "rejected":
        raise AssertionError(f"Expected status=rejected, got {body}")
    message = body.get("message") or ""
    if "already registered" not in message.lower():
        raise AssertionError(f"Expected duplicate absolute_path message, got {body}")
    if "absolute_path" not in message:
        raise AssertionError(f"Expected message to mention absolute_path, got {body}")


async def _duplicate_event_id_idempotent(ctx: EvalCaseContext) -> None:
    """Re-POST same event_id + absolute_path is at-least-once safe (202 accepted)."""
    await ctx.log("Generating zip for duplicate event_id idempotent case (N=1)")
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "duplicate_event_id_idempotent", now=_historic_feed_base()
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    event_id = f"evt-dedupe-{uuid4().hex}"
    await ctx.log(f"Created {absolute_path} event_id={event_id}")
    await ctx.log(f"Computed SHA-256={checksum}")

    first = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
        event_id=event_id,
    )
    await ctx.log(f"First webhook HTTP {first.status_code}: {first.text}")
    if first.status_code != 202:
        raise AssertionError(f"Expected first POST HTTP 202, got {first.status_code}")
    first_body = first.json()
    if first_body.get("status") != "accepted":
        raise AssertionError(f"Expected first status=accepted, got {first_body}")
    if first_body.get("event_id") != event_id:
        raise AssertionError(f"Expected event_id={event_id}, got {first_body}")

    await ctx.log("Re-POSTing identical event_id + absolute_path (at-least-once retry)")
    second = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        checksum,
        client=ctx.http_client,
        event_id=event_id,
    )
    await ctx.log(f"Second webhook HTTP {second.status_code}: {second.text}")
    if second.status_code != 202:
        raise AssertionError(f"Expected second POST HTTP 202, got {second.status_code}")
    second_body = second.json()
    if second_body.get("status") != "accepted":
        raise AssertionError(f"Expected second status=accepted, got {second_body}")
    if second_body.get("event_id") != event_id:
        raise AssertionError(f"Expected event_id={event_id}, got {second_body}")
    await ctx.log(f"Duplicate event_id idempotent ok: event_id={event_id}")


async def _blank_event_id(ctx: EvalCaseContext) -> None:
    """Exercise bean-validation rejection for a blank event_id."""
    absolute_path = str(
        (ctx.output_dir / "evals" / "blank_event_id" / f"evt-{uuid4().hex}.zip").resolve()
    )
    await ctx.log("Calling webhook with blank event_id")

    response = await post_feed_arrived(
        ctx.ingest_api_base_url,
        ctx.access_token,
        absolute_path,
        "a" * 64,
        client=ctx.http_client,
        event_id="",
    )
    await ctx.log(f"Webhook HTTP {response.status_code}: {response.text}")

    if response.status_code != 400:
        raise AssertionError(f"Expected HTTP 400, got {response.status_code}")
    body = response.json()
    if body.get("status") != "rejected":
        raise AssertionError(f"Expected status=rejected, got {body}")


def _write_poison_pill_zip(path: Path) -> None:
    """Write a zip-slip archive that stager refuses to extract (IOException)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("../poison.json", '{"evil":true}')


async def _await_staging_failed_dlq(
    ctx: EvalCaseContext,
    *,
    ops_database_url: str,
    event_id: str,
    error_needles: tuple[str, ...],
) -> None:
    """Wait for webhook FAILED (max unzip attempts) + ops.feed_dlq STAGING_FAILED."""
    await ctx.log(
        "Polling farther ops schema until webhook is FAILED after max staging attempts "
        f"(event_id={event_id})..."
    )
    failed = await wait_for_webhook_failed(
        ops_database_url,
        event_id=event_id,
        min_attempts=3,
        timeout_s=90.0,
        poll_s=0.5,
        log=ctx.log,
    )
    if failed.attempt_count < 3:
        raise AssertionError(f"Expected attempt_count >= 3, got {failed.attempt_count}")
    if failed.feed_files != 0:
        raise AssertionError(
            f"Expected no feed_file rows for staging failure, got {failed.feed_files}"
        )
    error = (failed.last_error or "").lower()
    if not any(needle in error for needle in error_needles):
        raise AssertionError(
            f"Expected last_error to contain one of {error_needles!r}, got {failed.last_error!r}"
        )
    dlq = await wait_for_feed_dlq_for_event(
        ops_database_url,
        event_id=event_id,
        error_code="STAGING_FAILED",
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(
        f"Staging failure ok: status=FAILED attempts={failed.attempt_count} "
        f"error={failed.last_error!r} dlq_id={dlq.id} error_code={dlq.error_code}"
    )


async def _poison_pill_zip(ctx: EvalCaseContext) -> None:
    """Corrupt/unsafe zip is accepted by ingest, then FAILED + STAGING_FAILED DLQ after 3 tries."""
    ops_database_url = _require_ops_database_url(ctx)
    out_dir = ctx.output_dir / "evals" / "poison_pill_zip"
    zip_path = out_dir / f"client-portfolio-poison-{uuid4().hex}.zip"
    _write_poison_pill_zip(zip_path)
    absolute_path = str(zip_path.resolve())
    checksum = sha256_file(zip_path)
    await ctx.log(f"Created poison-pill zip (zip-slip) {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    event_id = await _post_accepted_webhook(ctx, absolute_path=absolute_path, checksum=checksum)
    await _await_staging_failed_dlq(
        ctx,
        ops_database_url=ops_database_url,
        event_id=event_id,
        error_needles=("escape", "zip"),
    )


async def _staging_checksum_failed_dlq(ctx: EvalCaseContext) -> None:
    """Accept a valid zip, tamper bytes on disk, then stager checksum → STAGING_FAILED DLQ."""
    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    await ctx.log(f"Staging checksum DLQ: generating valid zip run_id={run_id}")
    generated = generate_zip(
        1,
        ctx.output_dir / "evals" / "staging_checksum_failed_dlq",
        run_id=run_id,
        now=_historic_feed_base(),
    )
    zip_path = generated.zip_path.resolve()
    absolute_path = str(zip_path)
    checksum = sha256_file(zip_path)
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    event_id = await _post_accepted_webhook(ctx, absolute_path=absolute_path, checksum=checksum)
    # Ingest already verified the digest; mutate landing bytes before stager re-checks.
    # Tamper immediately so we win the race against the stager poll interval.
    with zip_path.open("ab") as handle:
        handle.write(b"\x00TAMPER")
    await ctx.log(
        f"Tampered landing zip after accept (new SHA-256={sha256_file(zip_path)}); "
        "stager should fail checksum verification"
    )
    await _await_staging_failed_dlq(
        ctx,
        ops_database_url=ops_database_url,
        event_id=event_id,
        error_needles=("checksum", "mismatch"),
    )


async def _stager_e2e(ctx: EvalCaseContext) -> None:
    """Zip → webhook → stager PROCESSED + feed_file rows (stops before outbox/etl)."""
    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    await ctx.log(f"Stager e2e: generating unique zip (N=1) run_id={run_id}")
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "stager_e2e", run_id=run_id, now=_historic_feed_base()
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    client_id = generated.payloads[0]["client_id"]
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    event_id = await _post_accepted_webhook(ctx, absolute_path=absolute_path, checksum=checksum)
    await ctx.log(
        "Polling farther ops schema for stager claim/process "
        f"(event_id={event_id}, client_id={client_id})..."
    )
    stager_snap = await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=client_id,
        expected_files=1,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    if stager_snap.claim_s is None or stager_snap.process_s is None or stager_snap.stager_s is None:
        raise AssertionError(
            "Stager timestamps incomplete after wait: "
            f"recorded_at={stager_snap.recorded_at} "
            f"claimed_at={stager_snap.claimed_at} "
            f"processed_at={stager_snap.processed_at}"
        )
    await ctx.log(
        f"Stager e2e ok: stager={stager_snap.stager_s:.2f}s "
        f"(claim={stager_snap.claim_s:.2f}s process={stager_snap.process_s:.2f}s) "
        f"feed_files={stager_snap.feed_files}"
    )


async def _pipeline_e2e(ctx: EvalCaseContext) -> None:
    """Zip → ingest webhook → stager → outbox/etl → current rows in portfolio.*."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)

    started = time.perf_counter()
    run_id = new_run_id()
    await ctx.log(f"E2E start: generating unique zip (N=1) run_id={run_id} for portfolio pipeline")
    t0 = time.perf_counter()
    generated = generate_zip(
        1, ctx.output_dir / "evals" / "pipeline_e2e", run_id=run_id, now=_historic_feed_base()
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    expected = generated.payloads[0]
    client_id = expected["client_id"]
    advisor_id = expected["advisor_id"]
    account_ids = [account["account_id"] for account in expected["accounts"]]
    cusips = [
        holding["cusip"] for account in expected["accounts"] for holding in account["holdings"]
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
    event_id = await _post_accepted_webhook(ctx, absolute_path=absolute_path, checksum=checksum)
    webhook_s = time.perf_counter() - t0
    await ctx.log(f"E2E stage webhook: {webhook_s:.2f}s")

    await ctx.log(
        f"Polling farther ops schema for stager claim/process timestamps (event_id={event_id})..."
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
        "Polling farther.portfolio.* for this run's advisor/client/account/holding/security rows..."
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
        f"(outbox → etl → portfolio.*) "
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


async def _multi_client_pipeline(ctx: EvalCaseContext) -> None:
    """Zip with N=3 clients → webhook → stager → portfolio for the whole run."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    client_count = 3
    run_id = new_run_id()
    await ctx.log(f"Multi-client e2e: generating unique zip N={client_count} run_id={run_id}")
    generated = generate_zip(
        client_count,
        ctx.output_dir / "evals" / "multi_client_pipeline",
        run_id=run_id,
        now=_historic_feed_base(),
    )
    absolute_path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(f"Created {absolute_path}")
    await ctx.log(f"Computed SHA-256={checksum}")

    event_id = await _post_accepted_webhook(ctx, absolute_path=absolute_path, checksum=checksum)
    await ctx.log(
        f"Polling farther ops schema for stager (event_id={event_id}, expected_files={client_count})..."
    )
    stager_snap = await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=None,
        expected_files=client_count,
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    if stager_snap.stager_s is None:
        raise AssertionError(
            "Stager timestamps incomplete after wait: "
            f"recorded_at={stager_snap.recorded_at} "
            f"claimed_at={stager_snap.claimed_at} "
            f"processed_at={stager_snap.processed_at}"
        )
    await ctx.log(f"Stager ready: {stager_snap.stager_s:.2f}s feed_files={stager_snap.feed_files}")

    await ctx.log(f"Polling farther.portfolio.* for run_id={run_id} N={client_count}...")
    snapshot = await wait_for_run_portfolio(
        ctx.portfolio_database_url,
        run_id=run_id,
        expected_clients=client_count,
        timeout_s=180.0,
        poll_s=1.0,
        log=ctx.log,
    )
    await ctx.log(
        f"Multi-client e2e ok: advisor={snapshot.advisors} "
        f"client={snapshot.clients} accounts={snapshot.accounts} "
        f"holdings={snapshot.holdings} securities={snapshot.securities}"
    )


def _entity_ids_from_payload(payload: dict) -> tuple[str, str, list[str], list[str], int]:
    """Return advisor_id, client_id, account_ids, unique cusips, holding count."""
    client_id = payload["client_id"]
    advisor_id = payload["advisor_id"]
    account_ids = [account["account_id"] for account in payload["accounts"]]
    cusips: list[str] = []
    holding_count = 0
    for account in payload["accounts"]:
        for holding in account["holdings"]:
            holding_count += 1
            cusip = holding["cusip"]
            if cusip not in cusips:
                cusips.append(cusip)
    return advisor_id, client_id, account_ids, cusips, holding_count


async def _entity_version_bump(ctx: EvalCaseContext) -> None:
    """Reload identical feed IDs twice; assert selective version policy.

    Account + holding always version; advisor/client/security stay at v1 when unchanged.
    """
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "entity_version_bump" / run_id
    portfolio_url = ctx.portfolio_database_url
    await ctx.log(f"Entity version bump: first load run_id={run_id}")

    t1 = _historic_feed_base()
    first = generate_zip(1, out_dir / "v1", now=t1, run_id=run_id)
    first_path = str(first.zip_path.resolve())
    first_checksum = sha256_file(first.zip_path)
    advisor_id, client_id, account_ids, cusips, holding_count = _entity_ids_from_payload(
        first.payloads[0]
    )
    await ctx.log(
        f"Created {first_path} client_id={client_id} advisor_id={advisor_id} "
        f"accounts={account_ids} cusips={cusips} holdings={holding_count}"
    )

    event_id_1 = await _post_accepted_webhook(
        ctx, absolute_path=first_path, checksum=first_checksum
    )
    await wait_for_stager(
        ops_database_url,
        event_id=event_id_1,
        client_id=client_id,
        expected_files=1,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    version_1 = await wait_for_portfolio_versions(
        portfolio_url,
        advisor_id=advisor_id,
        client_id=client_id,
        account_ids=account_ids,
        cusips=cusips,
        expected_holdings=holding_count,
        min_version=1,
        timeout_s=120.0,
        poll_s=1.0,
        log=ctx.log,
    )
    await ctx.log(f"First load versions: {version_1.summary()}")

    # Second zip: same entity IDs (same run_id), new landing file + checksum.
    await ctx.log(f"Entity version bump: second load for client_id={client_id}")
    second = generate_zip(1, out_dir / "v2", now=t1 + timedelta(seconds=2), run_id=run_id)
    second_path = str(second.zip_path.resolve())
    second_checksum = sha256_file(second.zip_path)
    if second_path == first_path:
        raise AssertionError("Expected distinct zip paths for version bump loads")
    second_ids = _entity_ids_from_payload(second.payloads[0])
    if second_ids[:4] != (advisor_id, client_id, account_ids, cusips):
        raise AssertionError(f"Expected same entity IDs across loads, got {second_ids[:4]}")
    await ctx.log(f"Created {second_path}")

    event_id_2 = await _post_accepted_webhook(
        ctx, absolute_path=second_path, checksum=second_checksum
    )
    await wait_for_stager(
        ops_database_url,
        event_id=event_id_2,
        client_id=client_id,
        expected_files=1,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )

    # Selective policy: accounts+holdings → v2; advisor/client/security stay v1.
    deadline = time.monotonic() + 120.0
    attempt = 0
    last: PortfolioVersionSnapshot | None = None
    while time.monotonic() < deadline:
        attempt += 1
        last = await fetch_portfolio_version_snapshot(
            portfolio_url,
            advisor_id=advisor_id,
            client_id=client_id,
            account_ids=account_ids,
            cusips=cusips,
        )
        accounts_ok = len(last.accounts) >= len(account_ids) and all(
            a.day_scoped_ready(min_version=2) for a in last.accounts
        )
        holdings_ok = len(last.holdings) >= holding_count and all(
            h.day_scoped_ready(min_version=2) for h in last.holdings
        )
        identity_ok = (
            last.advisor == EntityVersion(1, 0)
            and last.client == EntityVersion(1, 0)
            and len(last.securities) >= len(set(cusips))
            and all(s == EntityVersion(1, 0) for s in last.securities)
        )
        if accounts_ok and holdings_ok and identity_ok:
            await ctx.log(f"Entity version bump ok: {last.summary()}")
            return
        if attempt == 1 or attempt % 5 == 0:
            await ctx.log(
                f"Waiting for selective versions (attempt {attempt}): {last.summary()} "
                f"(want account/holding>=2, advisor/client/security=1/0)"
            )
        await asyncio.sleep(1.0)

    raise AssertionError(
        "Timed out waiting for selective version policy after identical reload: "
        f"{last.summary() if last else 'no snapshot'} "
        "(account+holding should be v2 with closed prior; "
        "advisor/client/security stay v1 with no closed prior)"
    )


def _client_json_sha256(payload: dict) -> str:
    """SHA-256 of staged client JSON bytes (matches ETL PayloadChecksum / write_payload_zip)."""
    return hashlib.sha256(json.dumps(payload, indent=2).encode("utf-8")).hexdigest()


def _zip_entry_sha256(zip_path: Path, entry_name: str) -> str:
    with zipfile.ZipFile(zip_path, mode="r") as archive:
        return hashlib.sha256(archive.read(entry_name)).hexdigest()


async def _duplicate_payload_checksum_skip(ctx: EvalCaseContext) -> None:
    """Same client JSON twice: matching checksum; second marks processed, no DLQ, no re-apply."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "duplicate_payload_checksum_skip" / run_id
    portfolio_url = ctx.portfolio_database_url
    now = _historic_feed_base()

    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 1],
        now=now,
        first_name="Dedupe",
        last_name="Client",
    )
    advisor_id, client_id, account_ids, cusips, holding_count = _entity_ids_from_payload(payload)
    entry_name = f"{client_id}.json"
    expected_checksum = _client_json_sha256(payload)
    await ctx.log(
        f"Duplicate payload checksum skip: run_id={run_id} client_id={client_id} "
        f"payload_sha256={expected_checksum}"
    )

    first = write_payload_zip(
        [payload],
        out_dir / "v1",
        now=now,
        run_id=run_id,
        label="v1",
    )
    second = write_payload_zip(
        [copy.deepcopy(payload)],
        out_dir / "v2",
        now=now + timedelta(seconds=2),
        run_id=run_id,
        label="v2",
    )
    first_entry_checksum = _zip_entry_sha256(first.zip_path, entry_name)
    second_entry_checksum = _zip_entry_sha256(second.zip_path, entry_name)
    if first_entry_checksum != expected_checksum or second_entry_checksum != expected_checksum:
        raise AssertionError(
            "Expected identical client JSON SHA-256 across both zips: "
            f"expected={expected_checksum} "
            f"v1={first_entry_checksum} v2={second_entry_checksum}"
        )
    if first.zip_path.resolve() == second.zip_path.resolve():
        raise AssertionError("Expected distinct landing zip paths for duplicate payload loads")
    await ctx.log(
        f"Zip entry checksums match: {expected_checksum} "
        f"(v1={first.zip_path.name} v2={second.zip_path.name})"
    )

    event_id_1 = await _post_accepted_webhook(
        ctx,
        absolute_path=str(first.zip_path.resolve()),
        checksum=sha256_file(first.zip_path),
    )
    await wait_for_stager(
        ops_database_url,
        event_id=event_id_1,
        client_id=client_id,
        expected_files=1,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    first_outbox = await wait_for_feed_file_processed(
        ops_database_url,
        event_id=event_id_1,
        client_id=client_id,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    version_1 = await wait_for_portfolio_versions(
        portfolio_url,
        advisor_id=advisor_id,
        client_id=client_id,
        account_ids=account_ids,
        cusips=cusips,
        expected_holdings=holding_count,
        min_version=1,
        timeout_s=120.0,
        poll_s=1.0,
        log=ctx.log,
    )
    applied = await fetch_payload_applied(ops_database_url, checksum=expected_checksum)
    if applied is None:
        raise AssertionError(
            f"Expected ops.feed_payload_applied row for checksum={expected_checksum}"
        )
    if applied.feed_file_id != first_outbox.feed_file_id:
        raise AssertionError(
            "Expected feed_payload_applied.feed_file_id to be the first outbox row: "
            f"applied={applied.feed_file_id} first={first_outbox.feed_file_id}"
        )
    if first_outbox.terminal_outcome != "loaded":
        raise AssertionError(
            f"Expected first feed_file terminal_outcome=loaded, got {first_outbox.terminal_outcome!r}"
        )
    if first_outbox.payload_checksum != expected_checksum:
        raise AssertionError(
            "Expected first feed_file payload_checksum to match client JSON SHA-256: "
            f"got={first_outbox.payload_checksum} expected={expected_checksum}"
        )
    await ctx.log(
        f"First load applied: versions={version_1.summary()} "
        f"feed_file_id={first_outbox.feed_file_id} checksum={applied.checksum} "
        f"terminal_outcome={first_outbox.terminal_outcome}"
    )

    event_id_2 = await _post_accepted_webhook(
        ctx,
        absolute_path=str(second.zip_path.resolve()),
        checksum=sha256_file(second.zip_path),
    )
    await wait_for_stager(
        ops_database_url,
        event_id=event_id_2,
        client_id=client_id,
        expected_files=1,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    second_outbox = await wait_for_feed_file_processed(
        ops_database_url,
        event_id=event_id_2,
        client_id=client_id,
        timeout_s=120.0,
        poll_s=0.5,
        log=ctx.log,
    )
    if second_outbox.feed_file_id == first_outbox.feed_file_id:
        raise AssertionError("Expected a distinct feed_file row for the duplicate payload zip")
    if second_outbox.terminal_outcome != "duplicate_payload":
        raise AssertionError(
            "Expected second feed_file terminal_outcome=duplicate_payload, "
            f"got {second_outbox.terminal_outcome!r}"
        )
    if second_outbox.payload_checksum != expected_checksum:
        raise AssertionError(
            "Expected second feed_file payload_checksum to match client JSON SHA-256: "
            f"got={second_outbox.payload_checksum} expected={expected_checksum}"
        )

    dlq_count = await count_feed_dlq_for_client(ops_database_url, client_id=client_id)
    if dlq_count != 0:
        raise AssertionError(
            f"Expected no ops.feed_dlq rows for duplicate payload client_id={client_id}, "
            f"got {dlq_count}"
        )

    # Duplicate path must not re-apply portfolio (account/holding stay at v1).
    version_2 = await fetch_portfolio_version_snapshot(
        portfolio_url,
        advisor_id=advisor_id,
        client_id=client_id,
        account_ids=account_ids,
        cusips=cusips,
    )
    accounts_ok = len(version_2.accounts) >= len(account_ids) and all(
        a.current_version == 1 and a.closed_versions == 0 for a in version_2.accounts
    )
    holdings_ok = len(version_2.holdings) >= holding_count and all(
        h.current_version == 1 and h.closed_versions == 0 for h in version_2.holdings
    )
    identity_ok = (
        version_2.advisor == EntityVersion(1, 0)
        and version_2.client == EntityVersion(1, 0)
        and len(version_2.securities) >= len(set(cusips))
        and all(s == EntityVersion(1, 0) for s in version_2.securities)
    )
    if not (accounts_ok and holdings_ok and identity_ok):
        raise AssertionError(
            "Duplicate payload must skip portfolio re-apply (all entities stay v1): "
            f"{version_2.summary()}"
        )

    applied_after = await fetch_payload_applied(ops_database_url, checksum=expected_checksum)
    if applied_after is None or applied_after.feed_file_id != first_outbox.feed_file_id:
        raise AssertionError(
            "Expected a single feed_payload_applied row still pointing at the first feed_file: "
            f"{applied_after}"
        )

    await ctx.log(
        "Duplicate payload checksum skip ok: "
        f"checksum={expected_checksum} "
        f"first_feed_file_id={first_outbox.feed_file_id} "
        f"second_feed_file_id={second_outbox.feed_file_id} "
        f"first_outcome={first_outbox.terminal_outcome} "
        f"second_outcome={second_outbox.terminal_outcome} "
        f"dlq_count=0 versions={version_2.summary()}"
    )


def _as_of_date(payload: dict) -> str:
    """UTC calendar date of last_updated (matches ETL as_of_date)."""
    return str(payload["last_updated"])[:10]


def _historic_feed_base(*, span_days: int = 0) -> datetime:
    """UTC noon far enough in the past that ``base + span_days`` is still before now.

    ETL rejects ``last_updated`` after current UTC (``FUTURE_LAST_UPDATED``). Every
    feed eval must use a historic stamp — never ``datetime.now`` — except the
    intentional future-DLQ case.
    """
    now = datetime.now(UTC)
    base = (now - timedelta(days=span_days + 1)).replace(hour=12, minute=0, second=0, microsecond=0)
    while base + timedelta(days=span_days) >= now:
        base -= timedelta(days=1)
    return base


def _feed_cash_amount(account: dict) -> float:
    for holding in account.get("holdings") or []:
        if holding.get("cusip") == CASH_CUSIP:
            return float(holding["market_value"])
    return 0.0


def _expected_view_keys(payload: dict) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for account in payload["accounts"]:
        for holding in account["holdings"]:
            keys.add((account["account_id"], holding["cusip"]))
    return keys


def _expected_view_quantities(payload: dict) -> dict[tuple[str, str], float]:
    qty: dict[tuple[str, str], float] = {}
    for account in payload["accounts"]:
        for holding in account["holdings"]:
            qty[(account["account_id"], holding["cusip"])] = float(holding["quantity"])
    return qty


async def _stage_payloads(
    ctx: EvalCaseContext,
    *,
    ops_database_url: str,
    out_dir: Path,
    run_id: str,
    label: str,
    payloads: list[dict],
    now: datetime,
) -> None:
    """Write payloads to a zip, POST webhook, wait for stager feed_file rows."""
    generated = write_payload_zip(
        payloads,
        out_dir / label,
        now=now,
        run_id=run_id,
        label=label,
    )
    path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(
        f"Snapshot zip {label}: path={path} clients={len(payloads)} "
        f"ids={[p['client_id'] for p in payloads]}"
    )
    event_id = await _post_accepted_webhook(ctx, absolute_path=path, checksum=checksum)
    # Omit client_id so feed_file count covers every entry in a multi-client zip.
    await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=None,
        expected_files=len(payloads),
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )


async def _load_holding_snapshot(
    ctx: EvalCaseContext,
    *,
    ops_database_url: str,
    out_dir: Path,
    run_id: str,
    label: str,
    holding_offsets: list[int] | None = None,
    now: datetime,
    quantity_by_offset: dict[int, float] | None = None,
    first_name: str = "Snapshot",
    last_name: str = "Client",
    email: str | None = None,
    unique_cusip: bool = True,
    account_holding_offsets: list[list[int]] | None = None,
) -> tuple[str, list[str]]:
    """POST one snapshot zip and wait for stager; return first account_id + its CUSIPs."""
    payload = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label=label,
        holding_offsets=holding_offsets,
        now=now,
        quantity_by_offset=quantity_by_offset,
        first_name=first_name,
        last_name=last_name,
        email=email,
        unique_cusip=unique_cusip,
        account_holding_offsets=account_holding_offsets,
    )
    account_id = payload["accounts"][0]["account_id"]
    # Security CUSIPs only — cash (CASHUSD001) is always present separately when cash_balance > 0.
    cusips = [h["cusip"] for h in payload["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP]
    return account_id, cusips


async def _load_snapshot_payload(
    ctx: EvalCaseContext,
    *,
    ops_database_url: str,
    out_dir: Path,
    run_id: str,
    label: str,
    holding_offsets: list[int] | None = None,
    now: datetime,
    quantity_by_offset: dict[int, float] | None = None,
    first_name: str = "Snapshot",
    last_name: str = "Client",
    email: str | None = None,
    unique_cusip: bool = True,
    account_holding_offsets: list[list[int]] | None = None,
    status: str = "ACTIVE",
    cash_balance: float | None = None,
) -> dict:
    """POST one snapshot zip and wait for stager; return the client payload."""
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=holding_offsets,
        now=now,
        quantity_by_offset=quantity_by_offset,
        first_name=first_name,
        last_name=last_name,
        email=email,
        unique_cusip=unique_cusip,
        account_holding_offsets=account_holding_offsets,
        status=status,
        cash_balance=cash_balance,
    )
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label=label,
        payloads=[payload],
        now=now,
    )
    account_id = payload["accounts"][0]["account_id"]
    cusips = [h["cusip"] for h in payload["accounts"][0]["holdings"]]
    await ctx.log(
        f"Holding snapshot {label}: account_id={account_id} cusips={cusips} "
        f"as_of={_as_of_date(payload)}"
    )
    return payload


async def _holding_snapshot(ctx: EvalCaseContext) -> None:
    """Full-account holding snapshot: update, add, partial sell, full sell, re-add."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "holding_snapshot" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    # 1) Seed A,B
    account_id, cusips_ab = await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="seed_ab",
        holding_offsets=[0, 1],
        now=t0,
    )
    cusip_a, cusip_b = cusips_ab
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 1, cusip_b: 1},
        log=ctx.log,
    )
    await ctx.log("Seed A,B ok")

    # 2) A,B still present with new quantities → same-day correction (version bump)
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="qty_change_ab",
        holding_offsets=[0, 1],
        now=t0 + timedelta(seconds=2),
        quantity_by_offset={0: 99.0, 1: 88.0},
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 2, cusip_b: 2},
        log=ctx.log,
    )
    await ctx.log("Quantity change A,B ok (new day/version)")

    # 3) Upsert add: A,B,C
    _, cusips_abc = await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="add_c",
        holding_offsets=[0, 1, 2],
        now=t0 + timedelta(seconds=4),
    )
    cusip_c = cusips_abc[2]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, cusip_c, CASH_CUSIP},
        min_versions={cusip_a: 3, cusip_b: 3, cusip_c: 1},
        log=ctx.log,
    )
    await ctx.log("Upsert add C ok")

    # 4) Soft delete partial: only A remains
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="keep_a",
        holding_offsets=[0],
        now=t0 + timedelta(seconds=6),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, CASH_CUSIP},
        min_versions={cusip_a: 4},
        log=ctx.log,
    )
    for sold in (cusip_b, cusip_c):
        await _assert_holding_closed(portfolio_url, account_id=account_id, cusip=sold)
    await ctx.log("Soft delete B,C ok")

    # 5) Soft delete all: empty holdings
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="sell_all",
        holding_offsets=[],
        now=t0 + timedelta(seconds=8),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={CASH_CUSIP},
        log=ctx.log,
    )
    for sold in (cusip_a, cusip_b, cusip_c):
        await _assert_holding_closed(portfolio_url, account_id=account_id, cusip=sold)
    await ctx.log("Soft delete all ok")

    # 6) Re-add A,B after full sell
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="readd_ab",
        holding_offsets=[0, 1],
        now=t0 + timedelta(seconds=10),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 5, cusip_b: 4},
        log=ctx.log,
    )
    await ctx.log("Holding snapshot ok: qty change, add, partial sell, full sell, re-add")


async def _assert_holding_closed(
    portfolio_url: str,
    *,
    account_id: str,
    cusip: str,
) -> None:
    version = await fetch_holding_version(portfolio_url, account_id=account_id, cusip=cusip)
    if version.current_version != 0 or version.closed_versions < 1:
        raise AssertionError(f"Expected {cusip} closed with no current row, got {version}")


async def _holding_alternating(ctx: EvalCaseContext) -> None:
    """AB → A → B → AB: sell one side, re-open the other, then both again."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "holding_alternating" / run_id
    t0 = _historic_feed_base(span_days=3)
    portfolio_url = ctx.portfolio_database_url

    # Day 1: A, B
    account_id, cusips_ab = await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_ab",
        holding_offsets=[0, 1],
        now=t0,
    )
    cusip_a, cusip_b = cusips_ab
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 1, cusip_b: 1},
        log=ctx.log,
    )
    await ctx.log("Day 1 A,B ok")

    # Day 2: A only (B sold). New as_of_date → holding version resets to 1.
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_a",
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
        quantity_by_offset={0: 11.0},
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, CASH_CUSIP},
        min_versions={cusip_a: 1},
        log=ctx.log,
    )
    await _assert_holding_closed(portfolio_url, account_id=account_id, cusip=cusip_b)
    await ctx.log("Day 2 A only (B closed) ok")

    # Day 3: B only (A sold, B re-opened after prior close). New day → v1.
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day3_b",
        holding_offsets=[1],
        now=t0 + timedelta(days=2),
        quantity_by_offset={1: 22.0},
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_b, CASH_CUSIP},
        min_versions={cusip_b: 1},
        log=ctx.log,
    )
    await _assert_holding_closed(portfolio_url, account_id=account_id, cusip=cusip_a)
    await ctx.log("Day 3 B only (A closed, B re-opened) ok")

    # Day 4: A, B again (A re-opened alongside B). New day → v1 each.
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day4_ab",
        holding_offsets=[0, 1],
        now=t0 + timedelta(days=3),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 1, cusip_b: 1},
        log=ctx.log,
    )
    await ctx.log("Holding alternating ok: day1 AB → day2 A → day3 B → day4 AB")


async def _client_profile_change(ctx: EvalCaseContext) -> None:
    """Same client_id: name change (e.g. marriage) and email change bump client version."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "client_profile_change" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url
    client_id = f"CLT-{run_id}-1"

    maiden_first = "Ada"
    maiden_last = "Lovelace"
    maiden_email = f"ada.lovelace.{run_id}@example.com"
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="before_marriage",
        holding_offsets=[0],
        now=t0,
        first_name=maiden_first,
        last_name=maiden_last,
        email=maiden_email,
    )
    before = await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name=maiden_first,
        last_name=maiden_last,
        email=maiden_email,
        min_version=1,
        log=ctx.log,
    )
    await ctx.log(
        f"Initial client profile ok: {before.first_name} {before.last_name} "
        f"<{before.email}> v{before.version_number}"
    )

    married_first = "Ada"
    married_last = "King"
    married_email = f"ada.king.{run_id}@example.com"
    await _load_holding_snapshot(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="after_marriage",
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
        first_name=married_first,
        last_name=married_last,
        email=married_email,
    )
    after = await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name=married_first,
        last_name=married_last,
        email=married_email,
        min_version=2,
        log=ctx.log,
    )
    if after.version_number < 2:
        raise AssertionError(f"Expected client version >= 2 after profile change, got {after}")
    await ctx.log(
        "Client profile change ok: "
        f"{maiden_first} {maiden_last} <{maiden_email}> → "
        f"{after.first_name} {after.last_name} <{after.email}> "
        f"v{after.version_number}"
    )


async def _client_advisor_change(ctx: EvalCaseContext) -> None:
    """Same client_id with a new advisor_id; both advisors keep a current row."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "client_advisor_change" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="advisor_a",
        holding_offsets=[0],
        now=t0,
        first_name="Casey",
        last_name="Client",
        email=f"casey.{run_id}@example.com",
    )
    client_id = day1["client_id"]
    advisor_a = day1["advisor_id"]
    await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name="Casey",
        last_name="Client",
        email=day1["email"],
        advisor_id=advisor_a,
        min_version=1,
        log=ctx.log,
    )
    await wait_for_current_advisor(portfolio_url, advisor_id=advisor_a, min_version=1, log=ctx.log)

    advisor_b = f"ADV-{run_id}-2"
    day2 = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
        first_name="Casey",
        last_name="Client",
        email=day1["email"],
    )
    day2["advisor_id"] = advisor_b
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="advisor_b",
        payloads=[day2],
        now=t0 + timedelta(days=1),
    )
    after = await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name="Casey",
        last_name="Client",
        email=day1["email"],
        advisor_id=advisor_b,
        min_version=2,
        log=ctx.log,
    )
    await wait_for_current_advisor(portfolio_url, advisor_id=advisor_a, min_version=1, log=ctx.log)
    await wait_for_current_advisor(portfolio_url, advisor_id=advisor_b, min_version=1, log=ctx.log)
    if after.advisor_id != advisor_b:
        raise AssertionError(
            f"Expected current client advisor_id={advisor_b}, got {after.advisor_id}"
        )
    await ctx.log(
        f"Client advisor change ok: {advisor_a} → {advisor_b} "
        f"(both advisors current; client v{after.version_number})"
    )


async def _malformed_json_no_partial_write(ctx: EvalCaseContext) -> None:
    """Malformed client JSON → DLQ; seeded portfolio rows stay unchanged."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "malformed_json_no_partial_write" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    seeded = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="seed_ok",
        holding_offsets=[0, 1],
        now=t0,
        first_name="Pat",
        last_name="Stable",
        email=f"pat.{run_id}@example.com",
    )
    client_id = seeded["client_id"]
    account_id = seeded["accounts"][0]["account_id"]
    cusips = {h["cusip"] for h in seeded["accounts"][0]["holdings"]}
    await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name="Pat",
        last_name="Stable",
        email=seeded["email"],
        advisor_id=seeded["advisor_id"],
        exact_version=1,
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=cusips,
        min_versions={c: 1 for c in cusips},
        log=ctx.log,
    )

    # Truncated JSON: stager stages the file; ETL Jackson parse → MALFORMED_JSON DLQ.
    bad_body = (
        f'{{"client_id":"{client_id}","advisor_id":"{seeded["advisor_id"]}",'
        f'"last_updated":"{seeded["last_updated"]}","accounts":['
    )
    generated = write_raw_client_zip(
        client_id=client_id,
        body=bad_body,
        output_dir=out_dir / "malformed",
        now=t0 + timedelta(days=1),
        run_id=run_id,
        label="malformed",
    )
    path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(f"Malformed zip: path={path} client_id={client_id}")
    event_id = await _post_accepted_webhook(ctx, absolute_path=path, checksum=checksum)
    await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=None,
        expected_files=1,
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=client_id,
        error_code="MALFORMED_JSON",
        log=ctx.log,
    )

    after = await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name="Pat",
        last_name="Stable",
        email=seeded["email"],
        advisor_id=seeded["advisor_id"],
        exact_version=1,
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    account_ver = await fetch_account_version(portfolio_url, account_id=account_id)
    if account_ver.current_version != 1 or account_ver.closed_versions != 0:
        raise AssertionError(f"Expected account untouched after malformed JSON, got {account_ver}")
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=cusips,
        min_versions={c: 1 for c in cusips},
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(
        f"Malformed JSON no partial write ok: dlq_id={dlq.id} "
        f"client v{after.version_number} holdings={sorted(cusips)} unchanged"
    )


async def _view_snapshot_matches_feed(ctx: EvalCaseContext) -> None:
    """v_client_holding rows match a single-account A/B/C feed day."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_snapshot_matches_feed" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    payload = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="abc",
        holding_offsets=[0, 1, 2],
        now=t0,
        quantity_by_offset={0: 11.0, 1: 22.0, 2: 33.0},
    )
    account_id = payload["accounts"][0]["account_id"]
    cusips = {h["cusip"] for h in payload["accounts"][0]["holdings"]}
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=cusips,
        log=ctx.log,
    )
    rows = await wait_for_view_holdings(
        portfolio_url,
        client_id=payload["client_id"],
        as_of_date=_as_of_date(payload),
        expected_keys=_expected_view_keys(payload),
        expected_count=len(_expected_view_keys(payload)),
        expected_quantities=_expected_view_quantities(payload),
        log=ctx.log,
    )
    await ctx.log(
        f"View snapshot matches feed ok: rows={len(rows)} cusips={sorted(r.cusip for r in rows)}"
    )


async def _view_no_cross_feed_security_blowup(ctx: EvalCaseContext) -> None:
    """Shared CUSIP history must not multiply target client view rows."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_no_cross_feed_security_blowup" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    noise_count = 12
    noise_payloads = [
        build_holding_snapshot_payload(
            run_id=f"{run_id}n{i:02d}",
            holding_offsets=[0, 1, 2],
            now=t0 + timedelta(seconds=i),
            unique_cusip=False,
            first_name="Noise",
            last_name=f"Client{i}",
            email=f"noise-{run_id}-{i}@example.com",
        )
        for i in range(noise_count)
    ]
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="noise_shared_cusip",
        payloads=noise_payloads,
        now=t0,
    )
    noise0 = noise_payloads[0]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=noise0["accounts"][0]["account_id"],
        expected_current_cusips={h["cusip"] for h in noise0["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    await ctx.log(f"Noise load ok: {noise_count} clients with shared template CUSIPs")

    target = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="target_abc",
        holding_offsets=[0, 1, 2],
        now=t0 + timedelta(seconds=30),
        unique_cusip=False,
        first_name="Target",
        last_name="Client",
        email=f"target-{run_id}@example.com",
    )
    account_id = target["accounts"][0]["account_id"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in target["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    rows = await wait_for_view_holdings(
        portfolio_url,
        client_id=target["client_id"],
        as_of_date=_as_of_date(target),
        expected_keys=_expected_view_keys(target),
        expected_count=len(_expected_view_keys(target)),
        log=ctx.log,
    )
    if len(rows) != len(_expected_view_keys(target)):
        raise AssertionError(
            f"Expected exactly {len(_expected_view_keys(target))} view rows "
            f"after shared-CUSIP noise, got {len(rows)}"
        )
    await ctx.log(
        f"View no cross-feed security blowup ok: rows={len(rows)} (noise_clients={noise_count})"
    )


async def _view_as_of_date_isolation(ctx: EvalCaseContext) -> None:
    """Each as_of_date shows that day's holdings only."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_as_of_date_isolation" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_ab",
        holding_offsets=[0, 1],
        now=t0,
    )
    account_id = day1["accounts"][0]["account_id"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in day1["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=day1["client_id"],
        as_of_date=_as_of_date(day1),
        expected_keys=_expected_view_keys(day1),
        expected_count=len(_expected_view_keys(day1)),
        log=ctx.log,
    )

    day2 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_a",
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in day2["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=day2["client_id"],
        as_of_date=_as_of_date(day2),
        expected_keys=_expected_view_keys(day2),
        expected_count=len(_expected_view_keys(day2)),
        log=ctx.log,
    )
    # Prior feed day must remain unchanged
    await wait_for_view_holdings(
        portfolio_url,
        client_id=day1["client_id"],
        as_of_date=_as_of_date(day1),
        expected_keys=_expected_view_keys(day1),
        expected_count=len(_expected_view_keys(day1)),
        log=ctx.log,
    )
    await ctx.log(f"View as-of isolation ok: {_as_of_date(day1)}=AB, {_as_of_date(day2)}=A")


async def _assert_view_matches_payload(
    portfolio_url: str,
    payload: dict,
    *,
    log,
) -> None:
    """Wait until write-model + v_client_holding match this feed day's keys and quantities."""
    for account in payload["accounts"]:
        await wait_for_account_holdings(
            portfolio_url,
            account_id=account["account_id"],
            expected_current_cusips={h["cusip"] for h in account["holdings"]},
            log=log,
        )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=payload["client_id"],
        as_of_date=_as_of_date(payload),
        expected_keys=_expected_view_keys(payload),
        expected_count=len(_expected_view_keys(payload)),
        expected_quantities=_expected_view_quantities(payload),
        log=log,
    )


def _account_ids(payload: dict) -> list[str]:
    return [account["account_id"] for account in payload["accounts"]]


async def _view_three_day_holding_changes(ctx: EvalCaseContext) -> None:
    """Same client + accounts across three as_of days; holdings/qty change each day."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_three_day_holding_changes" / run_id
    # Fixed noon UTC so each +1 day lands on a distinct calendar as_of_date.
    t0 = _historic_feed_base(span_days=2)
    portfolio_url = ctx.portfolio_database_url

    # Day 1: two accounts — ACC-0 has A,B; ACC-1 has A,B,C (baseline opening book).
    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_baseline",
        account_holding_offsets=[[0, 1], [0, 1, 2]],
        quantity_by_offset={0: 10.0, 1: 20.0, 2: 30.0},
        cash_balance=1000.0,
        now=t0,
    )
    await _assert_view_matches_payload(portfolio_url, day1, log=ctx.log)

    # Day 2: same accounts; sell A, keep/resize B, add/resize C; higher cash.
    day2 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_rebalance",
        account_holding_offsets=[[1, 2], [1, 2]],
        quantity_by_offset={1: 25.0, 2: 18.0},
        cash_balance=1500.0,
        now=t0 + timedelta(days=1),
    )
    if _account_ids(day2) != _account_ids(day1) or day2["client_id"] != day1["client_id"]:
        raise AssertionError(
            "Expected same client_id and account_ids across days: "
            f"day1 client={day1['client_id']} accounts={_account_ids(day1)} "
            f"day2 client={day2['client_id']} accounts={_account_ids(day2)}"
        )
    if _expected_view_keys(day2) == _expected_view_keys(day1):
        raise AssertionError("Day2 holdings keys must differ from day1")
    if _expected_view_quantities(day2) == _expected_view_quantities(day1):
        raise AssertionError("Day2 holding quantities must differ from day1")
    await _assert_view_matches_payload(portfolio_url, day2, log=ctx.log)

    # Day 3: same accounts; ACC-0 C only; ACC-1 re-adds A + larger C; lower cash.
    day3 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day3_trim",
        account_holding_offsets=[[2], [0, 2]],
        quantity_by_offset={0: 12.0, 2: 40.0},
        cash_balance=800.0,
        now=t0 + timedelta(days=2),
    )
    if _account_ids(day3) != _account_ids(day1) or day3["client_id"] != day1["client_id"]:
        raise AssertionError(
            "Expected same client_id and account_ids on day3: "
            f"day1={_account_ids(day1)} day3={_account_ids(day3)}"
        )
    if _expected_view_keys(day3) == _expected_view_keys(day2):
        raise AssertionError("Day3 holdings keys must differ from day2")
    await _assert_view_matches_payload(portfolio_url, day3, log=ctx.log)

    # Prior as_of days stay isolated; do not wait on current holdings (those are day3).
    await wait_for_view_holdings(
        portfolio_url,
        client_id=day1["client_id"],
        as_of_date=_as_of_date(day1),
        expected_keys=_expected_view_keys(day1),
        expected_count=len(_expected_view_keys(day1)),
        expected_quantities=_expected_view_quantities(day1),
        log=ctx.log,
    )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=day2["client_id"],
        as_of_date=_as_of_date(day2),
        expected_keys=_expected_view_keys(day2),
        expected_count=len(_expected_view_keys(day2)),
        expected_quantities=_expected_view_quantities(day2),
        log=ctx.log,
    )

    await ctx.log(
        "View three-day holding changes ok: "
        f"{_as_of_date(day1)} keys={sorted(_expected_view_keys(day1))} "
        f"{_as_of_date(day2)} keys={sorted(_expected_view_keys(day2))} "
        f"{_as_of_date(day3)} keys={sorted(_expected_view_keys(day3))} "
        f"accounts={_account_ids(day1)}"
    )


async def _view_multi_account_grouping(ctx: EvalCaseContext) -> None:
    """Two accounts on one client appear as separate view groups."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_multi_account_grouping" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    payload = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="two_accounts",
        account_holding_offsets=[[0, 1], [2]],
        now=t0,
    )
    acc0 = payload["accounts"][0]
    acc1 = payload["accounts"][1]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc0["account_id"],
        expected_current_cusips={h["cusip"] for h in acc0["holdings"]},
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc1["account_id"],
        expected_current_cusips={h["cusip"] for h in acc1["holdings"]},
        log=ctx.log,
    )
    rows = await wait_for_view_holdings(
        portfolio_url,
        client_id=payload["client_id"],
        as_of_date=_as_of_date(payload),
        expected_keys=_expected_view_keys(payload),
        expected_count=len(_expected_view_keys(payload)),
        log=ctx.log,
    )
    by_account: dict[str, list] = {}
    for row in rows:
        by_account.setdefault(row.account_id, []).append(row)
    if set(by_account) != {acc0["account_id"], acc1["account_id"]}:
        raise AssertionError(f"Unexpected accounts in view: {sorted(by_account)}")
    if len(by_account[acc0["account_id"]]) != 3:
        raise AssertionError(
            f"ACC-0 expected 3 holdings (2 + cash), got {by_account[acc0['account_id']]}"
        )
    if len(by_account[acc1["account_id"]]) != 2:
        raise AssertionError(
            f"ACC-1 expected 2 holdings (1 + cash), got {by_account[acc1['account_id']]}"
        )
    cash0 = by_account[acc0["account_id"]][0].cash_balance
    cash1 = by_account[acc1["account_id"]][0].cash_balance
    if abs(cash0 - _feed_cash_amount(acc0)) > 0.001:
        raise AssertionError(f"ACC-0 cash mismatch: view={cash0} feed={_feed_cash_amount(acc0)}")
    if abs(cash1 - _feed_cash_amount(acc1)) > 0.001:
        raise AssertionError(f"ACC-1 cash mismatch: view={cash1} feed={_feed_cash_amount(acc1)}")
    await ctx.log(f"View multi-account grouping ok: {acc0['account_id']}=3, {acc1['account_id']}=2")


async def _view_after_sell_and_readd(ctx: EvalCaseContext) -> None:
    """View tracks alternating AB → A → B → AB across as_of dates."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_after_sell_and_readd" / run_id
    t0 = _historic_feed_base(span_days=3)
    portfolio_url = ctx.portfolio_database_url

    steps: list[tuple[str, list[int]]] = [
        ("day1_ab", [0, 1]),
        ("day2_a", [0]),
        ("day3_b", [1]),
        ("day4_ab", [0, 1]),
    ]
    payloads: list[dict] = []
    account_id = ""
    for i, (label, offsets) in enumerate(steps):
        payload = await _load_snapshot_payload(
            ctx,
            ops_database_url=ops_database_url,
            out_dir=out_dir,
            run_id=run_id,
            label=label,
            holding_offsets=offsets,
            now=t0 + timedelta(days=i),
        )
        account_id = payload["accounts"][0]["account_id"]
        await wait_for_account_holdings(
            portfolio_url,
            account_id=account_id,
            expected_current_cusips={h["cusip"] for h in payload["accounts"][0]["holdings"]},
            log=ctx.log,
        )
        await wait_for_view_holdings(
            portfolio_url,
            client_id=payload["client_id"],
            as_of_date=_as_of_date(payload),
            expected_keys=_expected_view_keys(payload),
            expected_count=len(_expected_view_keys(payload)),
            log=ctx.log,
        )
        payloads.append(payload)

    # Spot-check day1 still AB after later sells/re-adds
    await wait_for_view_holdings(
        portfolio_url,
        client_id=payloads[0]["client_id"],
        as_of_date=_as_of_date(payloads[0]),
        expected_keys=_expected_view_keys(payloads[0]),
        expected_count=len(_expected_view_keys(payloads[0])),
        log=ctx.log,
    )
    await ctx.log(
        "View after sell and re-add ok: "
        + " → ".join(f"{_as_of_date(p)}={len(p['accounts'][0]['holdings'])}" for p in payloads)
    )


async def _view_empty_holdings_day(ctx: EvalCaseContext) -> None:
    """Full sell-off of securities leaves cash-only view rows for that as_of_date."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "view_empty_holdings_day" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    seeded = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="seed_ab",
        holding_offsets=[0, 1],
        now=t0,
    )
    account_id = seeded["accounts"][0]["account_id"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in seeded["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=seeded["client_id"],
        as_of_date=_as_of_date(seeded),
        expected_count=len(_expected_view_keys(seeded)),
        expected_keys=_expected_view_keys(seeded),
        log=ctx.log,
    )

    empty = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="sell_all",
        holding_offsets=[],
        now=t0 + timedelta(days=1),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in empty["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    await wait_for_view_holdings(
        portfolio_url,
        client_id=empty["client_id"],
        as_of_date=_as_of_date(empty),
        expected_count=len(_expected_view_keys(empty)),
        expected_keys=_expected_view_keys(empty),
        log=ctx.log,
    )
    # Prior day still has securities + cash
    await wait_for_view_holdings(
        portfolio_url,
        client_id=seeded["client_id"],
        as_of_date=_as_of_date(seeded),
        expected_count=len(_expected_view_keys(seeded)),
        expected_keys=_expected_view_keys(seeded),
        log=ctx.log,
    )
    await ctx.log(
        f"View empty holdings day ok: {_as_of_date(seeded)}="
        f"{len(_expected_view_keys(seeded))}, "
        f"{_as_of_date(empty)}={len(_expected_view_keys(empty))} (cash-only)"
    )


async def _assert_status_with_holdings(
    ctx: EvalCaseContext,
    *,
    portfolio_url: str,
    account_id: str,
    status: str,
    expected_cusips: set[str],
    as_of_date: str | None = None,
) -> None:
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status=status,
        min_version=1,
        as_of_date=as_of_date,
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=expected_cusips,
        log=ctx.log,
    )


async def _account_status_lifecycle(ctx: EvalCaseContext) -> None:
    """Walk every soft status with holdings, then CLOSED clears the book."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "account_status_lifecycle" / run_id
    t0 = _historic_feed_base(span_days=5)
    portfolio_url = ctx.portfolio_database_url

    # Soft holds keep the book; CLOSED is end-of-life (empty holdings expected).
    soft_steps: list[tuple[str, str]] = [
        ("active_ab", "ACTIVE"),
        ("pending_ab", "PENDING"),
        ("updating_ab", "UPDATING"),
        ("inactive_ab", "INACTIVE"),
        ("suspended_ab", "SUSPENDED"),
    ]
    account_id = ""
    cusips: set[str] = set()
    for day, (label, status) in enumerate(soft_steps):
        payload = await _load_snapshot_payload(
            ctx,
            ops_database_url=ops_database_url,
            out_dir=out_dir,
            run_id=run_id,
            label=label,
            holding_offsets=[0, 1],
            now=t0 + timedelta(days=day),
            status=status,
        )
        account_id = payload["accounts"][0]["account_id"]
        cusips = {h["cusip"] for h in payload["accounts"][0]["holdings"]}
        await _assert_status_with_holdings(
            ctx,
            portfolio_url=portfolio_url,
            account_id=account_id,
            status=status,
            expected_cusips=cusips,
            as_of_date=_as_of_date(payload),
        )
        await ctx.log(f"Soft status {status} kept holdings={sorted(cusips)}")

    closed = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="closed_empty",
        holding_offsets=[],
        now=t0 + timedelta(days=len(soft_steps)),
        status="CLOSED",
    )
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="CLOSED",
        min_version=1,
        as_of_date=_as_of_date(closed),
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=set(),
        log=ctx.log,
    )
    await ctx.log(
        "Account status lifecycle ok: "
        "ACTIVE→PENDING→UPDATING→INACTIVE→SUSPENDED (AB) → CLOSED(empty)"
    )


async def _account_status_aliases(ctx: EvalCaseContext) -> None:
    """Feed status aliases normalize to canonical enum values; holdings stay."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "account_status_aliases" / run_id
    t0 = _historic_feed_base(span_days=5)
    portfolio_url = ctx.portfolio_database_url

    # (feed status string, expected DB canonical, label)
    alias_steps: list[tuple[str, str, str]] = [
        ("Active", "ACTIVE", "alias_active"),
        ("Under Review", "PENDING", "alias_under_review"),
        ("Account Updated", "UPDATING", "alias_account_updated"),
        ("Restricted", "INACTIVE", "alias_restricted"),
        ("Suspended", "SUSPENDED", "alias_suspended"),
        ("Closed", "CLOSED", "alias_closed"),
    ]
    account_id = ""
    for day, (feed_status, canonical, label) in enumerate(alias_steps):
        holdings = [] if canonical == "CLOSED" else [0, 1]
        payload = await _load_snapshot_payload(
            ctx,
            ops_database_url=ops_database_url,
            out_dir=out_dir,
            run_id=run_id,
            label=label,
            holding_offsets=holdings,
            now=t0 + timedelta(days=day),
            status=feed_status,
        )
        account_id = payload["accounts"][0]["account_id"]
        expected_cusips = {h["cusip"] for h in payload["accounts"][0]["holdings"]}
        await wait_for_current_account(
            portfolio_url,
            account_id=account_id,
            status=canonical,
            min_version=1,
            as_of_date=_as_of_date(payload),
            log=ctx.log,
        )
        await wait_for_account_holdings(
            portfolio_url,
            account_id=account_id,
            expected_current_cusips=expected_cusips,
            log=ctx.log,
        )
        await ctx.log(
            f"Alias ok: feed={feed_status!r} → {canonical} "
            f"holdings={sorted(expected_cusips) if expected_cusips else '[]'}"
        )

    await ctx.log(
        "Account status aliases ok: Active/Under Review/Account Updated/Restricted/Suspended/Closed"
    )


async def _assert_poison_dlq_no_portfolio(
    ctx: EvalCaseContext,
    *,
    case_dir: str,
    label: str,
    error_code: str,
    payload: dict,
    run_id: str,
    now: datetime,
    ok_message: str,
) -> None:
    """Stage one poison payload; expect ops.feed_dlq and no current portfolio rows."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    out_dir = ctx.output_dir / "evals" / case_dir / run_id
    portfolio_url = ctx.portfolio_database_url
    client_id = payload["client_id"]
    account_id = payload["accounts"][0]["account_id"]

    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label=label,
        payloads=[payload],
        now=now,
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=client_id,
        error_code=error_code,
        log=ctx.log,
    )
    current = await fetch_current_account(portfolio_url, account_id=account_id)
    if current is not None:
        raise AssertionError(
            f"Expected no current account after {error_code} reject, got {current}"
        )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=set(),
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(f"{ok_message}: dlq_id={dlq.id} no current portfolio for {client_id}")


async def _total_value_rejected(ctx: EvalCaseContext) -> None:
    """Bad total_value → ops.feed_dlq; no current portfolio rows for that client."""
    t0 = _historic_feed_base()
    run_id = new_run_id()
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
    )
    payload["accounts"][0]["total_value"] = round(
        float(payload["accounts"][0]["total_value"]) + 1000.0, 2
    )
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="total_value_rejected",
        label="bad_total",
        error_code="TOTAL_VALUE",
        payload=payload,
        run_id=run_id,
        now=t0,
        ok_message="Total value rejected ok",
    )


async def _future_last_updated_dlq(ctx: EvalCaseContext) -> None:
    """last_updated in the future → ops.feed_dlq (FUTURE_LAST_UPDATED); no portfolio write."""
    t0 = datetime.now(UTC)
    run_id = new_run_id()
    future = t0 + timedelta(days=1)
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 1],
        now=future,
    )
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="future_last_updated_dlq",
        label="future_as_of",
        error_code="FUTURE_LAST_UPDATED",
        payload=payload,
        run_id=run_id,
        now=future,
        ok_message="Future last_updated DLQ ok",
    )


async def _closed_with_holdings_dlq(ctx: EvalCaseContext) -> None:
    """CLOSED account with non-empty holdings → ops.feed_dlq; no portfolio write."""
    t0 = _historic_feed_base()
    run_id = new_run_id()
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 1],
        now=t0,
        status="CLOSED",
    )
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="closed_with_holdings_dlq",
        label="closed_with_holdings",
        error_code="CLOSED_WITH_HOLDINGS",
        payload=payload,
        run_id=run_id,
        now=t0,
        ok_message="CLOSED with holdings DLQ ok",
    )


async def _unknown_account_status_dlq(ctx: EvalCaseContext) -> None:
    """Unrecognized account status → ops.feed_dlq; no portfolio write."""
    t0 = _historic_feed_base()
    run_id = new_run_id()
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
        status="FROZEN",
    )
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="unknown_account_status_dlq",
        label="unknown_status",
        error_code="UNKNOWN_STATUS",
        payload=payload,
        run_id=run_id,
        now=t0,
        ok_message="Unknown account status DLQ ok",
    )


async def _assert_account_immutable_dlq(
    ctx: EvalCaseContext,
    *,
    case_dir: str,
    mutate: Callable[[dict], None],
    ok_message: str,
) -> None:
    """Seed a valid account, reload with an illegal immutable change → ACCOUNT_IMMUTABLE DLQ."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / case_dir / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    seeded = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="seed_ok",
        holding_offsets=[0, 1],
        now=t0,
    )
    account_id = seeded["accounts"][0]["account_id"]
    cusips = {h["cusip"] for h in seeded["accounts"][0]["holdings"]}
    seed_as_of = _as_of_date(seeded)
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        as_of_date=seed_as_of,
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=cusips,
        min_versions={c: 1 for c in cusips},
        log=ctx.log,
    )

    bad = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0, 1],
        now=t0 + timedelta(days=1),
        first_name=seeded["first_name"],
        last_name=seeded["last_name"],
        email=seeded["email"],
    )
    mutate(bad)
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="immutable_poison",
        payloads=[bad],
        now=t0 + timedelta(days=1),
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=bad["client_id"],
        error_code="ACCOUNT_IMMUTABLE",
        log=ctx.log,
    )

    account_ver = await fetch_account_version(portfolio_url, account_id=account_id)
    if account_ver.current_version != 1 or account_ver.closed_versions != 0:
        raise AssertionError(
            f"Expected account untouched after ACCOUNT_IMMUTABLE, got {account_ver}"
        )
    after = await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        as_of_date=seed_as_of,
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    if after.version_number != 1:
        raise AssertionError(f"Expected account version 1 after immutable reject, got {after}")
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=cusips,
        min_versions={c: 1 for c in cusips},
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(
        f"{ok_message}: dlq_id={dlq.id} account={account_id} "
        f"v{after.version_number} as_of={after.as_of_date} holdings unchanged"
    )


async def _account_opened_date_immutable_dlq(ctx: EvalCaseContext) -> None:
    """Changing opened_date on an existing account → ACCOUNT_IMMUTABLE DLQ."""

    def mutate(payload: dict) -> None:
        payload["accounts"][0]["opened_date"] = "2099-01-01"

    await _assert_account_immutable_dlq(
        ctx,
        case_dir="account_opened_date_immutable_dlq",
        mutate=mutate,
        ok_message="Opened-date immutable DLQ ok",
    )


async def _account_type_immutable_dlq(ctx: EvalCaseContext) -> None:
    """Changing account_type on an existing account → ACCOUNT_IMMUTABLE DLQ."""

    def mutate(payload: dict) -> None:
        payload["accounts"][0]["account_type"] = "TRUST"

    await _assert_account_immutable_dlq(
        ctx,
        case_dir="account_type_immutable_dlq",
        mutate=mutate,
        ok_message="Account-type immutable DLQ ok",
    )


async def _account_custodian_immutable_dlq(ctx: EvalCaseContext) -> None:
    """Changing custodian on an existing account → ACCOUNT_IMMUTABLE DLQ."""

    def mutate(payload: dict) -> None:
        payload["accounts"][0]["custodian"] = "Other Custodian"

    await _assert_account_immutable_dlq(
        ctx,
        case_dir="account_custodian_immutable_dlq",
        mutate=mutate,
        ok_message="Custodian immutable DLQ ok",
    )


async def _account_client_id_immutable_dlq(ctx: EvalCaseContext) -> None:
    """Same account_id under a different client_id → ACCOUNT_IMMUTABLE DLQ."""

    def mutate(payload: dict) -> None:
        payload["client_id"] = f"{payload['client_id']}-OTHER"
        payload["advisor_id"] = f"{payload['advisor_id']}-OTHER"
        payload["email"] = f"other.{payload['email']}"

    await _assert_account_immutable_dlq(
        ctx,
        case_dir="account_client_id_immutable_dlq",
        mutate=mutate,
        ok_message="Account client_id immutable DLQ ok",
    )


async def _missing_field_dlq(ctx: EvalCaseContext) -> None:
    """Missing required total_value → ops.feed_dlq (MISSING_FIELD); no portfolio write."""
    t0 = _historic_feed_base()
    run_id = new_run_id()
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
    )
    del payload["accounts"][0]["total_value"]
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="missing_field_dlq",
        label="missing_total_value",
        error_code="MISSING_FIELD",
        payload=payload,
        run_id=run_id,
        now=t0,
        ok_message="Missing field DLQ ok",
    )


async def _type_mismatch_dlq(ctx: EvalCaseContext) -> None:
    """Non-numeric quantity → ops.feed_dlq (TYPE_MISMATCH); no portfolio write."""
    t0 = _historic_feed_base()
    run_id = new_run_id()
    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
    )
    # Corrupt a security holding quantity (not cash) so Jackson fails type coercion.
    for holding in payload["accounts"][0]["holdings"]:
        if holding["cusip"] != CASH_CUSIP:
            holding["quantity"] = "not-a-number"
            break
    await _assert_poison_dlq_no_portfolio(
        ctx,
        case_dir="type_mismatch_dlq",
        label="bad_quantity_type",
        error_code="TYPE_MISMATCH",
        payload=payload,
        run_id=run_id,
        now=t0,
        ok_message="Type mismatch DLQ ok",
    )


async def _type_mismatch_dlq_repair_resubmit(ctx: EvalCaseContext) -> None:
    """TYPE_MISMATCH → ops-console repair → resubmit → portfolio load."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")
    if not ctx.ops_console_base_url:
        raise EvalSkipped("OPS_CONSOLE_BASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    ops_console = ctx.ops_console_base_url.rstrip("/")
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "type_mismatch_dlq_repair_resubmit" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    good_payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
    )
    client_id = good_payload["client_id"]
    account_id = good_payload["accounts"][0]["account_id"]
    equity_cusip = next(
        h["cusip"] for h in good_payload["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP
    )

    bad_payload = copy.deepcopy(good_payload)
    for holding in bad_payload["accounts"][0]["holdings"]:
        if holding["cusip"] != CASH_CUSIP:
            holding["quantity"] = "not-a-number"
            break

    await ctx.log(f"Type-mismatch repair/resubmit: staging poison client_id={client_id}")
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir / "poison",
        run_id=run_id,
        label="bad_quantity_type",
        payloads=[bad_payload],
        now=t0,
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=client_id,
        error_code="TYPE_MISMATCH",
        log=ctx.log,
    )
    before = await fetch_current_account(portfolio_url, account_id=account_id)
    if before is not None:
        raise AssertionError(f"Expected no portfolio before repair, got {before}")

    repaired_body = json.dumps(good_payload, indent=2) + "\n"
    headers = {"Authorization": f"Bearer {ctx.access_token}", "Content-Type": "application/json"}
    await ctx.log(f"Repairing DLQ dlq_id={dlq.dlq_id} via ops-console")
    repair_res = await ctx.http_client.put(
        f"{ops_console}/api/dlq/{dlq.dlq_id}",
        headers=headers,
        json={"payload": repaired_body},
        timeout=60.0,
    )
    if repair_res.status_code != 200:
        raise AssertionError(
            f"ops-console repair failed: status={repair_res.status_code} body={repair_res.text}"
        )
    repaired = repair_res.json()
    if repaired.get("entry", {}).get("status") != "REPAIRED":
        raise AssertionError(f"Expected REPAIRED after save, got {repaired.get('entry')}")

    await ctx.log(f"Resubmitting DLQ dlq_id={dlq.dlq_id} via ops-console")
    resubmit_res = await ctx.http_client.post(
        f"{ops_console}/api/dlq/resubmit",
        headers=headers,
        json={"dlqIds": [dlq.dlq_id]},
        timeout=60.0,
    )
    if resubmit_res.status_code != 200:
        raise AssertionError(
            f"ops-console resubmit failed: status={resubmit_res.status_code} "
            f"body={resubmit_res.text}"
        )
    resubmit_body = resubmit_res.json()
    resubmit_event_id = resubmit_body.get("eventId")
    if not resubmit_event_id:
        raise AssertionError(f"Resubmit response missing eventId: {resubmit_body}")

    await wait_for_stager(
        ops_database_url,
        event_id=resubmit_event_id,
        client_id=client_id,
        expected_files=1,
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={equity_cusip, CASH_CUSIP},
        min_versions={equity_cusip: 1},
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await wait_for_live_dlq_status(
        ops_database_url,
        dlq_id=dlq.dlq_id,
        status="PROCESSED",
        timeout_s=180.0,
        poll_s=1.0,
        log=ctx.log,
    )
    await ctx.log(
        f"Type-mismatch repair/resubmit ok: dlq_id={dlq.dlq_id} "
        f"resubmit_event_id={resubmit_event_id} account={account_id}"
    )


async def _client_id_mismatch_dlq(ctx: EvalCaseContext) -> None:
    """Zip entry client_id ≠ JSON client_id → CLIENT_ID_MISMATCH DLQ; no portfolio write."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "client_id_mismatch_dlq" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
    )
    zip_client_id = payload["client_id"]
    json_client_id = f"{zip_client_id}-JSON"
    account_id = payload["accounts"][0]["account_id"]
    mismatched = copy.deepcopy(payload)
    mismatched["client_id"] = json_client_id

    generated = write_raw_client_zip(
        client_id=zip_client_id,
        body=json.dumps(mismatched, indent=2),
        output_dir=out_dir / "mismatch",
        now=t0,
        run_id=run_id,
        label="client_id_mismatch",
    )
    path = str(generated.zip_path.resolve())
    checksum = sha256_file(generated.zip_path)
    await ctx.log(f"Client-id mismatch zip: path={path} zip={zip_client_id} json={json_client_id}")
    event_id = await _post_accepted_webhook(ctx, absolute_path=path, checksum=checksum)
    await wait_for_stager(
        ops_database_url,
        event_id=event_id,
        client_id=None,
        expected_files=1,
        timeout_s=180.0,
        poll_s=0.5,
        log=ctx.log,
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=zip_client_id,
        error_code="CLIENT_ID_MISMATCH",
        log=ctx.log,
    )
    current = await fetch_current_account(portfolio_url, account_id=account_id)
    if current is not None:
        raise AssertionError(f"Expected no current account after CLIENT_ID_MISMATCH, got {current}")
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips=set(),
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(
        f"Client-id mismatch DLQ ok: dlq_id={dlq.id} zip={zip_client_id} json={json_client_id}"
    )


async def _account_balances_update(ctx: EvalCaseContext) -> None:
    """Reload same account with new cash holding + as_of; prior account version closed."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "account_balances_update" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_balances",
        holding_offsets=[0],
        now=t0,
    )
    account_id = day1["accounts"][0]["account_id"]
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day1),
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in day1["accounts"][0]["holdings"]},
        log=ctx.log,
    )

    day2_payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
        quantity_by_offset={0: 15.0},
        cash_balance=2500.0,
    )
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_balances",
        payloads=[day2_payload],
        now=t0 + timedelta(days=1),
    )
    after = await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day2_payload),
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={h["cusip"] for h in day2_payload["accounts"][0]["holdings"]},
        log=ctx.log,
    )
    cash_holding = await fetch_current_holding(
        portfolio_url, account_id=account_id, cusip=CASH_CUSIP
    )
    if cash_holding is None or abs(cash_holding.quantity - 2500.0) > 0.001:
        raise AssertionError(f"Expected cash holding qty=2500, got {cash_holding}")
    versions = await fetch_account_version(portfolio_url, account_id=account_id)
    if versions.closed_versions < 1 or versions.current_version < 1:
        raise AssertionError(f"Expected prior day history + current day row, got {versions}")
    await ctx.log(
        f"Account balances update ok: cash={cash_holding.quantity} "
        f"total={day2_payload['accounts'][0]['total_value']} as_of={after.as_of_date} "
        f"v={versions.current_version}/{versions.closed_versions}"
    )


async def _security_cusip_ticker_identity(ctx: EvalCaseContext) -> None:
    """Same CUSIP with new ticker is a new security_id; old holding closes, new opens."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "security_cusip_identity" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="cusip_seed",
        holding_offsets=[0],
        now=t0,
    )
    equity = next(h for h in day1["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP)
    cusip = equity["cusip"]
    original_ticker = equity["ticker"]
    account_id = day1["accounts"][0]["account_id"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )
    before = await wait_for_current_security(
        portfolio_url,
        cusip=cusip,
        ticker=original_ticker,
        min_version=1,
        log=ctx.log,
    )

    day2 = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0 + timedelta(seconds=5),
    )
    equity2 = next(h for h in day2["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP)
    equity2["ticker"] = "REBRAND"
    equity2["description"] = f"Rebranded security ({run_id})"
    equity2["cusip"] = cusip
    day2["accounts"][0]["total_value"] = round(
        sum(float(h["market_value"]) for h in day2["accounts"][0]["holdings"]),
        2,
    )
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="cusip_rebrand",
        payloads=[day2],
        now=t0 + timedelta(seconds=5),
    )
    after = await wait_for_current_security(
        portfolio_url,
        cusip=cusip,
        ticker="REBRAND",
        description=f"Rebranded security ({run_id})",
        min_version=1,
        log=ctx.log,
    )
    if after.security_id == before.security_id:
        raise AssertionError(
            f"Expected new security_id for ticker change, both={after.security_id}"
        )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )
    await ctx.log(
        f"Security CUSIP+ticker identity ok: "
        f"{before.security_id}/{original_ticker} → {after.security_id}/REBRAND"
    )


async def _holding_cross_account_isolation(ctx: EvalCaseContext) -> None:
    """Sell CUSIP X from ACC-0 only; ACC-1 keeps the same CUSIP current."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "holding_cross_account_isolation" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    seeded = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="both_hold_x",
        account_holding_offsets=[[0], [0]],
        now=t0,
    )
    acc0 = seeded["accounts"][0]["account_id"]
    acc1 = seeded["accounts"][1]["account_id"]
    cusip = seeded["accounts"][0]["holdings"][0]["cusip"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc0,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc1,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )

    await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="sell_acc0_only",
        account_holding_offsets=[[], [0]],
        now=t0 + timedelta(seconds=5),
    )
    # ACC-0 sold the equity but keeps the cash holding.
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc0,
        expected_current_cusips={CASH_CUSIP},
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc1,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )
    closed = await fetch_holding_version(portfolio_url, account_id=acc0, cusip=cusip)
    if closed.current_version != 0 or closed.closed_versions < 1:
        raise AssertionError(
            f"ACC-0 expected closed holding, got "
            f"v={closed.current_version}/{closed.closed_versions}"
        )
    still = await fetch_holding_version(portfolio_url, account_id=acc1, cusip=cusip)
    if still.current_version < 1:
        raise AssertionError(
            f"ACC-1 expected current holding, got v={still.current_version}/{still.closed_versions}"
        )
    await ctx.log(
        f"Holding cross-account isolation ok: sold {cusip} from {acc0}; "
        f"{acc1} still current v{still.current_version}"
    )


async def _partial_account_feed_dlq(ctx: EvalCaseContext) -> None:
    """Day1 ACC-0+ACC-1; day2 only ACC-0 → PARTIAL_ACCOUNT_FEED DLQ; seeded rows unchanged."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "partial_account_feed_dlq" / run_id
    t0 = _historic_feed_base(span_days=1)
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_both_accounts",
        account_holding_offsets=[[0], [1]],
        now=t0,
    )
    client_id = day1["client_id"]
    acc0 = day1["accounts"][0]["account_id"]
    acc1 = day1["accounts"][1]["account_id"]
    cusip0 = next(h["cusip"] for h in day1["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP)
    cusip1 = next(h["cusip"] for h in day1["accounts"][1]["holdings"] if h["cusip"] != CASH_CUSIP)
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc0,
        expected_current_cusips={cusip0, CASH_CUSIP},
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc1,
        expected_current_cusips={cusip1, CASH_CUSIP},
        log=ctx.log,
    )
    before_acc0 = await wait_for_current_account(
        portfolio_url,
        account_id=acc0,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day1),
        log=ctx.log,
    )
    before_acc1 = await wait_for_current_account(
        portfolio_url,
        account_id=acc1,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day1),
        log=ctx.log,
    )

    # Poison: omit ACC-1 while it is still open (non-CLOSED).
    day2 = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
        quantity_by_offset={0: 42.0},
    )
    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_acc0_only",
        payloads=[day2],
        now=t0 + timedelta(days=1),
    )
    dlq = await wait_for_feed_dlq(
        ops_database_url,
        client_id=client_id,
        error_code="PARTIAL_ACCOUNT_FEED",
        log=ctx.log,
    )

    after_acc0 = await wait_for_current_account(
        portfolio_url,
        account_id=acc0,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day1),
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    after_acc1 = await fetch_current_account(portfolio_url, account_id=acc1)
    if after_acc0.version_number != before_acc0.version_number:
        raise AssertionError(
            f"Expected ACC-0 untouched after PARTIAL_ACCOUNT_FEED, "
            f"got v{before_acc0.version_number}→{after_acc0.version_number}"
        )
    if after_acc1 is None or after_acc1.version_number != before_acc1.version_number:
        raise AssertionError(
            f"Expected ACC-1 untouched after PARTIAL_ACCOUNT_FEED, got {after_acc1}"
        )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc0,
        expected_current_cusips={cusip0, CASH_CUSIP},
        min_versions={cusip0: 1},
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=acc1,
        expected_current_cusips={cusip1, CASH_CUSIP},
        min_versions={cusip1: 1},
        timeout_s=30.0,
        poll_s=0.5,
        log=ctx.log,
    )
    await ctx.log(
        f"Partial account feed DLQ ok: dlq_id={dlq.id} omitted={acc1} seeded accounts unchanged"
    )


async def _duplicate_holding_cusip_in_account(ctx: EvalCaseContext) -> None:
    """Two holdings with the same CUSIP in one account → last-wins quantity."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "duplicate_holding_cusip_in_account" / run_id
    t0 = _historic_feed_base()
    portfolio_url = ctx.portfolio_database_url

    payload = build_holding_snapshot_payload(
        run_id=run_id,
        holding_offsets=[0],
        now=t0,
        quantity_by_offset={0: 10.0},
    )
    # holdings are [equity, cash]; duplicate the equity line (last-wins after validate)
    equity = next(h for h in payload["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP)
    cash = next(h for h in payload["accounts"][0]["holdings"] if h["cusip"] == CASH_CUSIP)
    cusip = equity["cusip"]
    price = float(equity["price"])
    second = {
        **equity,
        "quantity": 25.0,
        "market_value": round(25.0 * price, 2),
        "cost_basis": round(25.0 * price * 0.9, 2),
    }
    payload["accounts"][0]["holdings"] = [equity, second, cash]
    payload["accounts"][0]["total_value"] = round(
        sum(float(h["market_value"]) for h in payload["accounts"][0]["holdings"]),
        2,
    )
    account_id = payload["accounts"][0]["account_id"]

    await _stage_payloads(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="duplicate_cusip",
        payloads=[payload],
        now=t0,
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip, CASH_CUSIP},
        log=ctx.log,
    )
    holding = await fetch_current_holding(portfolio_url, account_id=account_id, cusip=cusip)
    if holding is None:
        raise AssertionError(f"Expected current holding for {account_id}/{cusip}")
    if abs(holding.quantity - 25.0) > 1e-6:
        raise AssertionError(f"Expected last-wins quantity=25.0, got {holding.quantity}")
    # Same-feed duplicates are collapsed before insert — one current row, no version bump.
    versions = await fetch_holding_version(portfolio_url, account_id=account_id, cusip=cusip)
    if versions.current_version != 1 or versions.closed_versions != 0:
        raise AssertionError(
            f"Expected single insert after same-feed last-wins, got "
            f"v={versions.current_version}/{versions.closed_versions}"
        )
    await ctx.log(
        f"Duplicate holding CUSIP ok: account={account_id} cusip={cusip} "
        f"qty={holding.quantity} (last-wins) "
        f"v={versions.current_version}/{versions.closed_versions}"
    )


async def _at_most_one_current_row(ctx: EvalCaseContext) -> None:
    """After multi-step reload, each client/account/holding key has one current row."""
    if not ctx.portfolio_database_url:
        raise EvalSkipped("PORTFOLIO_DATABASE_URL not configured")

    ops_database_url = _require_ops_database_url(ctx)
    run_id = new_run_id()
    out_dir = ctx.output_dir / "evals" / "at_most_one_current_row" / run_id
    t0 = _historic_feed_base(span_days=2)
    portfolio_url = ctx.portfolio_database_url

    day1 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day1_ab",
        holding_offsets=[0, 1],
        now=t0,
    )
    client_id = day1["client_id"]
    account_id = day1["accounts"][0]["account_id"]
    equities = [h for h in day1["accounts"][0]["holdings"] if h["cusip"] != CASH_CUSIP]
    cusip_a = equities[0]["cusip"]
    cusip_b = equities[1]["cusip"]
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        log=ctx.log,
    )

    await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day2_a_only",
        holding_offsets=[0],
        now=t0 + timedelta(days=1),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, CASH_CUSIP},
        min_versions={cusip_a: 1},
        log=ctx.log,
    )

    day3 = await _load_snapshot_payload(
        ctx,
        ops_database_url=ops_database_url,
        out_dir=out_dir,
        run_id=run_id,
        label="day3_ab",
        holding_offsets=[0, 1],
        now=t0 + timedelta(days=2),
    )
    await wait_for_account_holdings(
        portfolio_url,
        account_id=account_id,
        expected_current_cusips={cusip_a, cusip_b, CASH_CUSIP},
        min_versions={cusip_a: 1, cusip_b: 1},
        log=ctx.log,
    )
    # Unchanged client profile does not version across identical reloads.
    await wait_for_current_client(
        portfolio_url,
        client_id=client_id,
        first_name=day1["first_name"],
        last_name=day1["last_name"],
        email=day1["email"],
        min_version=1,
        log=ctx.log,
    )
    await wait_for_current_account(
        portfolio_url,
        account_id=account_id,
        status="ACTIVE",
        min_version=1,
        as_of_date=_as_of_date(day3),
        log=ctx.log,
    )

    dupes = await fetch_duplicate_current_keys(portfolio_url, client_id=client_id)
    if dupes:
        raise AssertionError(f"Expected at most one current row per business key, found: {dupes}")
    await ctx.log(
        f"At-most-one current row ok: client={client_id} account={account_id} after AB→A→AB reload"
    )


def cases_for_section(section: str) -> list[EvalCase]:
    """Return golden cases for a UI suite section (`integration` or `dlq`)."""
    return [case for case in GOLDEN_CASES if case.section == section]


def all_labels(*, section: str | None = None) -> list[str]:
    """Stable sorted unique labels across golden cases (optionally one section)."""
    cases = GOLDEN_CASES if section is None else cases_for_section(section)
    found_labels: set[str] = set()
    for case in cases:
        found_labels.update(case.labels)
    return sorted(found_labels)


GOLDEN_CASES: list[EvalCase] = [
    EvalCase(
        case_id="checksum_match",
        name="Checksum match accepts feed",
        description="Valid zip + matching SHA-256 must return 202 accepted.",
        run=_checksum_match,
        labels=(
            "ingest",
            "checksum",
        ),
    ),
    EvalCase(
        case_id="checksum_mismatch",
        name="Checksum mismatch rejects feed",
        description="Valid zip + incorrect SHA-256 must return 422 rejected.",
        run=_checksum_mismatch,
        labels=(
            "ingest",
            "checksum",
        ),
    ),
    EvalCase(
        case_id="file_missing",
        name="Missing file rejects feed",
        description="Webhook for a non-existent absolute_path must return 400 rejected.",
        run=_file_missing,
        labels=(
            "ingest",
            "validation",
        ),
    ),
    EvalCase(
        case_id="unsupported_checksum_algorithm",
        name="Unsupported checksum algorithm rejects feed",
        description="Unknown checksum_algorithm (e.g. MD5) must return 400 with accepted values.",
        run=_unsupported_checksum_algorithm,
        labels=(
            "ingest",
            "checksum",
            "validation",
        ),
    ),
    EvalCase(
        case_id="blank_event_id",
        name="Blank event_id rejects feed",
        description="Webhook with empty event_id must return 400 rejected.",
        run=_blank_event_id,
        labels=(
            "ingest",
            "validation",
        ),
    ),
    EvalCase(
        case_id="duplicate_absolute_path",
        name="Duplicate absolute_path rejects feed",
        description=(
            "Second webhook for an already-accepted absolute_path must return "
            "400 rejected (unique constraint mapped to invalid input)."
        ),
        run=_duplicate_absolute_path,
        labels=(
            "ingest",
            "idempotency",
        ),
    ),
    EvalCase(
        case_id="duplicate_event_id_idempotent",
        name="Duplicate event_id is idempotent accept",
        description=(
            "Re-POST of the same event_id and absolute_path (at-least-once retry) "
            "returns 202 accepted without a second ops.webhook_event row."
        ),
        run=_duplicate_event_id_idempotent,
        labels=(
            "ingest",
            "idempotency",
        ),
    ),
    EvalCase(
        case_id="stager_e2e",
        name="Stager processes accepted webhook",
        description=(
            "Generate a unique feed, POST webhook, then poll farther (ops schema) until "
            "the webhook is PROCESSED and feed_file rows exist."
        ),
        run=_stager_e2e,
        labels=(
            "stager",
            "pipeline",
        ),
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
        labels=(
            "pipeline",
            "portfolio",
            "e2e",
        ),
    ),
    EvalCase(
        case_id="multi_client_pipeline",
        name="Multi-client feed reaches portfolio schema",
        description=(
            "Generate a zip with 3 unique clients, POST webhook, wait for stager "
            "feed_file rows for all entries, then poll portfolio.* for the run."
        ),
        run=_multi_client_pipeline,
        labels=(
            "pipeline",
            "portfolio",
            "multi-client",
        ),
    ),
    EvalCase(
        case_id="entity_version_bump",
        name="Reload bumps entity versions",
        description=(
            "Load the same advisor/client/account/security/holding IDs twice via "
            "distinct zips; account+holding current versions become 2 with a closed "
            "prior, while unchanged advisor/client/security stay at version 1."
        ),
        run=_entity_version_bump,
        labels=(
            "versioning",
            "portfolio",
            "accounts",
            "holdings",
        ),
    ),
    EvalCase(
        case_id="duplicate_payload_checksum_skip",
        name="Identical client JSON skips reload without DLQ",
        description=(
            "Stage the same client JSON bytes twice via distinct landing zips. "
            "Payload SHA-256 matches; the second outbox row is marked processed with "
            "terminal_outcome=duplicate_payload (and matching payload_checksum), "
            "no ops.feed_dlq, and no portfolio version bump."
        ),
        run=_duplicate_payload_checksum_skip,
        labels=(
            "pipeline",
            "portfolio",
            "idempotency",
        ),
    ),
    EvalCase(
        case_id="holding_snapshot",
        name="Holding feed is a full account snapshot",
        description=(
            "For one account: load A,B; change A,B quantities (same-day new "
            "version); add C; drop B,C (absent that day); sell all; "
            "re-add A,B. Assert current CUSIP set and holding versions each step."
        ),
        run=_holding_snapshot,
        labels=(
            "holdings",
            "versioning",
            "snapshot",
        ),
    ),
    EvalCase(
        case_id="holding_alternating",
        name="Alternating sell and re-open of A/B",
        description=(
            "Day1 A,B → day2 A only (B closed) → day3 B only (A closed, B "
            "re-opened) → day4 A,B (A re-opened). Covers swap + dual re-add."
        ),
        run=_holding_alternating,
        labels=(
            "holdings",
            "versioning",
            "snapshot",
        ),
    ),
    EvalCase(
        case_id="client_profile_change",
        name="Client name and email change",
        description=(
            "Reload the same client_id with a new last name (e.g. after marriage) "
            "and a new email; assert the current client row reflects both and "
            "version_number is at least 2."
        ),
        run=_client_profile_change,
        labels=(
            "clients",
            "versioning",
        ),
    ),
    EvalCase(
        case_id="client_advisor_change",
        name="Client advisor reassignment",
        description=(
            "Same client_id reloaded with a new advisor_id; current client points at the "
            "new advisor and both advisors keep a current row (deferred RI)."
        ),
        run=_client_advisor_change,
        labels=(
            "clients",
            "advisors",
            "versioning",
        ),
    ),
    EvalCase(
        case_id="view_snapshot_matches_feed",
        name="View rows match feed snapshot",
        description=(
            "Load A,B,C for one account; assert v_client_holding has exactly those "
            "three rows with matching CUSIPs and quantities for that as_of_date."
        ),
        run=_view_snapshot_matches_feed,
        labels=(
            "view",
            "holdings",
            "snapshot",
        ),
    ),
    EvalCase(
        case_id="view_no_cross_feed_security_blowup",
        name="Shared CUSIP history does not inflate view",
        description=(
            "Load many other clients on shared template CUSIPs, then a target with "
            "three holdings; assert v_client_holding still returns exactly 3 rows "
            "(regression for overlap-join cartesian blowup)."
        ),
        run=_view_no_cross_feed_security_blowup,
        labels=(
            "view",
            "securities",
            "isolation",
        ),
    ),
    EvalCase(
        case_id="view_as_of_date_isolation",
        name="View isolates holdings by as_of_date",
        description=(
            "Day1 A,B then day2 A only; each as_of_date's view matches that day, "
            "and day1 stays AB after day2 loads."
        ),
        run=_view_as_of_date_isolation,
        labels=(
            "view",
            "holdings",
            "as-of",
        ),
    ),
    EvalCase(
        case_id="view_three_day_holding_changes",
        name="View tracks three-day holding changes",
        description=(
            "Same client and accounts across three as_of days with distinct holding "
            "sets and quantities; v_client_holding matches each day (keys + qty) and "
            "prior days stay stable after later loads."
        ),
        run=_view_three_day_holding_changes,
        labels=(
            "view",
            "holdings",
            "as-of",
            "multi-account",
        ),
    ),
    EvalCase(
        case_id="view_multi_account_grouping",
        name="View groups holdings by account",
        description=(
            "One client with ACC-0 (A,B) and ACC-1 (C); view has 3 rows split by "
            "account_id with matching per-account cash holding (asset_class=CASH)."
        ),
        run=_view_multi_account_grouping,
        labels=(
            "view",
            "accounts",
            "multi-account",
        ),
    ),
    EvalCase(
        case_id="view_after_sell_and_readd",
        name="View tracks sell and re-add across days",
        description=(
            "AB → A → B → AB across four as_of dates; view matches each day and "
            "prior days remain stable."
        ),
        run=_view_after_sell_and_readd,
        labels=(
            "view",
            "holdings",
            "as-of",
        ),
    ),
    EvalCase(
        case_id="view_empty_holdings_day",
        name="View empty after full sell-off",
        description=(
            "Seed A,B (+ cash) then sell securities; sell-off as_of_date keeps "
            "cash-only view rows while the prior day still shows A,B + cash."
        ),
        run=_view_empty_holdings_day,
        labels=(
            "view",
            "holdings",
            "cash",
        ),
    ),
    EvalCase(
        case_id="account_status_lifecycle",
        name="Account status soft hold vs closed",
        description=(
            "ACTIVE→PENDING→UPDATING→INACTIVE→SUSPENDED keep A,B holdings; "
            "CLOSED with empty book clears current holdings. DB enum enforced."
        ),
        run=_account_status_lifecycle,
        labels=(
            "accounts",
            "status",
            "holdings",
        ),
    ),
    EvalCase(
        case_id="account_status_aliases",
        name="Account status feed aliases normalize",
        description=(
            "Feed aliases (Under Review, Account Updated, Restricted, …) persist "
            "as canonical enum values; soft aliases keep holdings; Closed clears."
        ),
        run=_account_status_aliases,
        labels=(
            "accounts",
            "status",
            "normalization",
        ),
    ),
    EvalCase(
        case_id="account_balances_update",
        name="Account cash and total_value update",
        description=(
            "Reload the same account with new cash holding amount, total_value checksum, and as_of_date; "
            "current row matches and a closed prior version exists."
        ),
        run=_account_balances_update,
        labels=(
            "accounts",
            "balances",
            "versioning",
        ),
    ),
    EvalCase(
        case_id="security_cusip_identity",
        name="CUSIP+ticker identity (ticker change = new security)",
        description=(
            "Same CUSIP with a new ticker allocates a new security_id; prior holding "
            "closes and a new holding opens on the new security."
        ),
        run=_security_cusip_ticker_identity,
        labels=(
            "securities",
            "holdings",
            "identity",
        ),
    ),
    EvalCase(
        case_id="holding_cross_account_isolation",
        name="Holding sell is per-account",
        description=(
            "ACC-0 and ACC-1 both hold CUSIP X; sell from ACC-0 only; ACC-1 holding stays current."
        ),
        run=_holding_cross_account_isolation,
        labels=(
            "holdings",
            "accounts",
            "isolation",
            "multi-account",
        ),
    ),
    EvalCase(
        case_id="duplicate_holding_cusip_in_account",
        name="Duplicate holding CUSIP last-wins",
        description=(
            "Two holdings with the same CUSIP in one account: ETL keeps last quantity "
            "via same-feed collapse (single insert, no version bump)."
        ),
        run=_duplicate_holding_cusip_in_account,
        labels=(
            "holdings",
            "dedup",
        ),
    ),
    EvalCase(
        case_id="at_most_one_current_row",
        name="At most one current row per key",
        description=(
            "After AB→A→AB reload, unchanged client stays v1; account/holdings version; "
            "each business key still has exactly one current row."
        ),
        run=_at_most_one_current_row,
        labels=(
            "versioning",
            "integrity",
        ),
    ),
    # --- DLQ section (expect ops.feed_dlq; no successful portfolio write for poison payload) ---
    EvalCase(
        case_id="poison_pill_zip",
        name="Poison-pill zip fails terminally",
        description=(
            "Zip-slip archive passes checksum and is accepted, then stager fails "
            "unzip 3 times, marks the webhook FAILED, and writes ops.feed_dlq "
            "(STAGING_FAILED; no feed_file rows). Ops may reset to ACCEPTED via DLQ."
        ),
        run=_poison_pill_zip,
        section="dlq",
        labels=(
            "stager",
            "security",
            "dlq",
        ),
    ),
    EvalCase(
        case_id="staging_checksum_failed_dlq",
        name="Post-accept checksum tamper → STAGING_FAILED DLQ",
        description=(
            "Valid zip is accepted with matching SHA-256, then landing bytes are tampered. "
            "Stager re-verify fails 3x -> webhook FAILED + ops.feed_dlq (STAGING_FAILED)."
        ),
        run=_staging_checksum_failed_dlq,
        section="dlq",
        labels=(
            "stager",
            "dlq",
            "security",
        ),
    ),
    EvalCase(
        case_id="partial_account_feed_dlq",
        name="Partial client feed goes to DLQ",
        description=(
            "Day1 ACC-0+ACC-1; day2 only ACC-0 omits an open account → ops.feed_dlq "
            "(PARTIAL_ACCOUNT_FEED); seeded accounts/holdings unchanged."
        ),
        run=_partial_account_feed_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "snapshot",
            "integrity",
        ),
    ),
    EvalCase(
        case_id="malformed_json_no_partial_write",
        name="Malformed JSON does not partial-write",
        description=(
            "After a valid seed load, truncated/invalid client JSON writes ops.feed_dlq "
            "(MALFORMED_JSON) and leaves the seeded portfolio rows unchanged."
        ),
        run=_malformed_json_no_partial_write,
        section="dlq",
        labels=(
            "dlq",
            "validation",
            "integrity",
        ),
    ),
    EvalCase(
        case_id="total_value_rejected",
        name="Total value mismatch goes to DLQ",
        description=(
            "Feed with total_value outside ±0.02 of cash+holdings writes ops.feed_dlq "
            "(TOTAL_VALUE) and creates no current account/holding rows."
        ),
        run=_total_value_rejected,
        section="dlq",
        labels=(
            "dlq",
            "validation",
            "balances",
        ),
    ),
    EvalCase(
        case_id="future_last_updated_dlq",
        name="Future last_updated goes to DLQ",
        description=(
            "Client feed with last_updated after current UTC writes ops.feed_dlq "
            "(FUTURE_LAST_UPDATED); only historic snapshots are accepted; no portfolio write."
        ),
        run=_future_last_updated_dlq,
        section="dlq",
        labels=(
            "dlq",
            "validation",
            "as-of",
        ),
    ),
    EvalCase(
        case_id="closed_with_holdings_dlq",
        name="CLOSED with holdings goes to DLQ",
        description=(
            "CLOSED account with non-empty holdings writes ops.feed_dlq "
            "(CLOSED_WITH_HOLDINGS) and creates no current portfolio rows."
        ),
        run=_closed_with_holdings_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "status",
            "holdings",
        ),
    ),
    EvalCase(
        case_id="unknown_account_status_dlq",
        name="Unknown account status goes to DLQ",
        description=(
            "Unrecognized account status (e.g. FROZEN) writes ops.feed_dlq "
            "(UNKNOWN_STATUS) and creates no current portfolio rows."
        ),
        run=_unknown_account_status_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "status",
            "validation",
        ),
    ),
    EvalCase(
        case_id="account_opened_date_immutable_dlq",
        name="Opened-date change goes to DLQ",
        description=(
            "After a valid seed, changing account opened_date writes ops.feed_dlq "
            "(ACCOUNT_IMMUTABLE) and leaves the seeded account/holdings unchanged."
        ),
        run=_account_opened_date_immutable_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "immutable",
        ),
    ),
    EvalCase(
        case_id="account_type_immutable_dlq",
        name="Account-type change goes to DLQ",
        description=(
            "Changing immutable account_type on an existing account_id writes "
            "ops.feed_dlq (ACCOUNT_IMMUTABLE); seeded rows stay at version 1."
        ),
        run=_account_type_immutable_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "immutable",
        ),
    ),
    EvalCase(
        case_id="account_custodian_immutable_dlq",
        name="Custodian change goes to DLQ",
        description=(
            "Changing immutable custodian on an existing account_id writes "
            "ops.feed_dlq (ACCOUNT_IMMUTABLE); seeded rows stay at version 1."
        ),
        run=_account_custodian_immutable_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "immutable",
        ),
    ),
    EvalCase(
        case_id="account_client_id_immutable_dlq",
        name="Account client reassignment goes to DLQ",
        description=(
            "Same account_id under a different client_id writes ops.feed_dlq "
            "(ACCOUNT_IMMUTABLE); original account ownership stays unchanged."
        ),
        run=_account_client_id_immutable_dlq,
        section="dlq",
        labels=(
            "dlq",
            "accounts",
            "immutable",
            "clients",
        ),
    ),
    EvalCase(
        case_id="missing_field_dlq",
        name="Missing total_value goes to DLQ",
        description=(
            "Account missing required total_value writes ops.feed_dlq "
            "(MISSING_FIELD) and creates no current portfolio rows."
        ),
        run=_missing_field_dlq,
        section="dlq",
        labels=(
            "dlq",
            "validation",
        ),
    ),
    EvalCase(
        case_id="type_mismatch_dlq",
        name="Type mismatch goes to DLQ",
        description=(
            "Non-numeric holding quantity writes ops.feed_dlq (TYPE_MISMATCH) "
            "and creates no current portfolio rows."
        ),
        run=_type_mismatch_dlq,
        section="dlq",
        labels=(
            "dlq",
            "validation",
            "holdings",
        ),
    ),
    EvalCase(
        case_id="type_mismatch_dlq_repair_resubmit",
        name="Type mismatch DLQ repair and resubmit loads portfolio",
        description=(
            "Non-numeric quantity → TYPE_MISMATCH DLQ; ops-console repair with correct types; "
            "resubmit; wait until portfolio tables are loaded and DLQ is PROCESSED."
        ),
        run=_type_mismatch_dlq_repair_resubmit,
        section="dlq",
        labels=(
            "dlq",
            "validation",
            "holdings",
            "resubmit",
            "ops-console",
        ),
    ),
    EvalCase(
        case_id="client_id_mismatch_dlq",
        name="Zip vs JSON client_id mismatch goes to DLQ",
        description=(
            "Zip entry name client_id differing from JSON client_id writes "
            "ops.feed_dlq (CLIENT_ID_MISMATCH) and creates no portfolio rows."
        ),
        run=_client_id_mismatch_dlq,
        section="dlq",
        labels=(
            "dlq",
            "clients",
            "validation",
            "integrity",
        ),
    ),
]
