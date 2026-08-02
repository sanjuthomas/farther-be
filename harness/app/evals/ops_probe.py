from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse, urlunparse

import psycopg

LogFn = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class StagerSnapshot:
    feed_files: int
    webhook_processed: bool
    recorded_at: datetime | None = None
    claimed_at: datetime | None = None
    processed_at: datetime | None = None

    def ready(self, *, expected_files: int) -> bool:
        return (
            self.feed_files >= expected_files
            and self.webhook_processed
            and self.recorded_at is not None
            and self.claimed_at is not None
            and self.processed_at is not None
        )

    @property
    def claim_s(self) -> float | None:
        """Scheduler wait: recorded_at → claimed_at."""
        if self.recorded_at is None or self.claimed_at is None:
            return None
        return max(0.0, (self.claimed_at - self.recorded_at).total_seconds())

    @property
    def process_s(self) -> float | None:
        """Unzip + feed_file write: claimed_at → processed_at."""
        if self.claimed_at is None or self.processed_at is None:
            return None
        return max(0.0, (self.processed_at - self.claimed_at).total_seconds())

    @property
    def stager_s(self) -> float | None:
        """End-to-end stager from ingest record to PROCESSED."""
        if self.recorded_at is None or self.processed_at is None:
            return None
        return max(0.0, (self.processed_at - self.recorded_at).total_seconds())


def derive_ops_database_url(portfolio_database_url: str) -> str:
    """Map .../farther → .../farther_ops when OPS_DATABASE_URL is unset."""
    parsed = urlparse(portfolio_database_url)
    path = parsed.path.rstrip("/")
    if path.endswith("/farther_ops"):
        return portfolio_database_url
    if path.endswith("/farther"):
        return urlunparse(parsed._replace(path=f"{path}_ops"))
    raise ValueError(
        "Cannot derive OPS_DATABASE_URL from PORTFOLIO_DATABASE_URL; "
        "set OPS_DATABASE_URL explicitly"
    )


async def fetch_stager_snapshot(
    database_url: str,
    *,
    event_id: str,
    client_id: str | None = None,
) -> StagerSnapshot:
    def _query() -> StagerSnapshot:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                      (SELECT COUNT(*)::int
                         FROM ops.feed_file
                        WHERE event_id = %s
                          AND (%s::text IS NULL OR client_id = %s)),
                      w.status = 'PROCESSED'::ops.webhook_event_status,
                      w.recorded_at,
                      w.claimed_at,
                      w.processed_at
                    FROM ops.webhook_event w
                    WHERE w.event_id = %s
                    """,
                    (event_id, client_id, client_id, event_id),
                )
                row = cur.fetchone()
                if row is None:
                    return StagerSnapshot(0, False)
                return StagerSnapshot(
                    feed_files=int(row[0]),
                    webhook_processed=bool(row[1]),
                    recorded_at=row[2],
                    claimed_at=row[3],
                    processed_at=row[4],
                )

    return await asyncio.to_thread(_query)


async def wait_for_stager(
    database_url: str,
    *,
    event_id: str,
    client_id: str | None = None,
    expected_files: int = 1,
    timeout_s: float = 120.0,
    poll_s: float = 0.5,
    log: LogFn | None = None,
) -> StagerSnapshot:
    """Poll until stager has unzipped and written feed_file rows for this event."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: StagerSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_stager_snapshot(
            database_url, event_id=event_id, client_id=client_id
        )
        if last.ready(expected_files=expected_files):
            if log is not None:
                await log(
                    "Stager ready: "
                    f"feed_files={last.feed_files} "
                    f"claim={last.claim_s:.2f}s process={last.process_s:.2f}s "
                    f"(recorded→claimed→processed)"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for stager (attempt {attempt}): "
                f"feed_files={last.feed_files} "
                f"webhook_processed={last.webhook_processed} "
                f"claimed_at={'set' if last.claimed_at else 'null'} "
                f"processed_at={'set' if last.processed_at else 'null'}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        f"Timed out after {timeout_s:.0f}s waiting for stager "
        f"event_id={event_id} client_id={client_id or '*'} "
        f"expected_files={expected_files}"
    )
    if last is not None:
        detail += (
            f" (last: feed_files={last.feed_files} "
            f"webhook_processed={last.webhook_processed} "
            f"claimed_at={last.claimed_at} processed_at={last.processed_at})"
        )
    raise AssertionError(detail)
