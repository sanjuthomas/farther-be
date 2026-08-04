"""Headless golden-eval runner for local smoke and CI (password grant, no browser)."""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from app.auth import password_grant_access_token
from app.config import load_settings
from app.evals.cases import cases_for_section
from app.evals.models import EvalSummary
from app.evals.runner import EvalRunner


async def run_suite(
    *,
    section: str,
    access_token: str,
    ingest_api_base_url: str,
    output_dir: Path,
    portfolio_database_url: str | None,
    ops_database_url: str | None,
    ops_console_base_url: str | None,
    fail_on_skip: bool,
) -> EvalSummary:
    cases = cases_for_section(section)
    runner = EvalRunner(
        access_token=access_token,
        ingest_api_base_url=ingest_api_base_url,
        output_dir=output_dir,
        portfolio_database_url=portfolio_database_url,
        ops_database_url=ops_database_url,
        ops_console_base_url=ops_console_base_url,
        cases=cases,
    )
    summary: EvalSummary | None = None
    async for event in runner.run():
        if event.type == "log":
            print(event.payload.get("message", ""), flush=True)
        elif event.type == "done":
            if event.payload.get("busy"):
                raise RuntimeError("Eval suite already in progress")
            raw = event.payload.get("summary") or {}
            summary = EvalSummary(
                passed=int(raw.get("passed", 0)),
                failed=int(raw.get("failed", 0)),
                skipped=int(raw.get("skipped", 0)),
                running=int(raw.get("running", 0)),
                pending=int(raw.get("pending", 0)),
                total=int(raw.get("total", 0)),
            )
    if summary is None:
        raise RuntimeError(f"No summary returned for section={section}")
    print(
        f"section={section} passed={summary.passed} failed={summary.failed} "
        f"skipped={summary.skipped} total={summary.total}",
        flush=True,
    )
    if summary.failed > 0:
        raise SystemExit(1)
    if fail_on_skip and summary.skipped > 0:
        print(
            f"Treating {summary.skipped} skipped case(s) as failure (CI / --fail-on-skip)",
            flush=True,
        )
        raise SystemExit(1)
    return summary


async def async_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run farther-be harness golden evals headlessly")
    parser.add_argument(
        "--section",
        choices=("integration", "dlq", "all"),
        default="all",
        help="Which suite to run (default: all = integration then dlq)",
    )
    parser.add_argument(
        "--username",
        default=os.getenv("EVAL_USERNAME", "admin"),
        help="Keycloak username for password grant",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("EVAL_PASSWORD", "admin"),
        help="Keycloak password for password grant",
    )
    parser.add_argument(
        "--fail-on-skip",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Exit non-zero if any case is skipped (default: true for CI)",
    )
    args = parser.parse_args(argv)

    settings = load_settings()
    print(f"Password-granting token as {args.username!r}…", flush=True)
    access_token = await password_grant_access_token(
        settings,
        username=args.username,
        password=args.password,
    )
    sections = ["integration", "dlq"] if args.section == "all" else [args.section]
    for section in sections:
        print(f"=== golden evals: {section} ===", flush=True)
        await run_suite(
            section=section,
            access_token=access_token,
            ingest_api_base_url=settings.ingest_api_base_url,
            output_dir=Path(settings.output_dir),
            portfolio_database_url=settings.portfolio_database_url or None,
            ops_database_url=settings.ops_database_url or None,
            ops_console_base_url=settings.ops_console_base_url or None,
            fail_on_skip=args.fail_on_skip,
        )
    print("All requested golden eval suites passed.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> None:
    try:
        raise SystemExit(asyncio.run(async_main(argv)))
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
