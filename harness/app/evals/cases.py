from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable
from uuid import uuid4

import httpx

from app.checksum import sha256_file
from app.feed_generator import generate_zip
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
]
