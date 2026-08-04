from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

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
    """Ops tables live in the same database as portfolio (schemas ops + portfolio)."""
    return portfolio_database_url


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
        last = await fetch_stager_snapshot(database_url, event_id=event_id, client_id=client_id)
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


@dataclass(frozen=True)
class FailedWebhookSnapshot:
    status: str
    attempt_count: int
    last_error: str | None
    failed_at: datetime | None
    feed_files: int

    def ready(self, *, min_attempts: int) -> bool:
        return (
            self.status == "FAILED"
            and self.attempt_count >= min_attempts
            and self.failed_at is not None
            and self.feed_files == 0
        )


async def fetch_failed_webhook_snapshot(
    database_url: str,
    *,
    event_id: str,
) -> FailedWebhookSnapshot:
    def _query() -> FailedWebhookSnapshot:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                      w.status::text,
                      w.attempt_count,
                      w.last_error,
                      w.failed_at,
                      (SELECT COUNT(*)::int
                         FROM ops.feed_file f
                        WHERE f.event_id = w.event_id)
                    FROM ops.webhook_event w
                    WHERE w.event_id = %s
                    """,
                    (event_id,),
                )
                row = cur.fetchone()
                if row is None:
                    return FailedWebhookSnapshot("MISSING", 0, None, None, 0)
                return FailedWebhookSnapshot(
                    status=str(row[0]),
                    attempt_count=int(row[1] or 0),
                    last_error=row[2],
                    failed_at=row[3],
                    feed_files=int(row[4]),
                )

    return await asyncio.to_thread(_query)


async def wait_for_webhook_failed(
    database_url: str,
    *,
    event_id: str,
    min_attempts: int = 3,
    timeout_s: float = 90.0,
    poll_s: float = 0.5,
    log: LogFn | None = None,
) -> FailedWebhookSnapshot:
    """Poll until stager marks the webhook FAILED after max unzip attempts."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: FailedWebhookSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_failed_webhook_snapshot(database_url, event_id=event_id)
        if last.ready(min_attempts=min_attempts):
            if log is not None:
                await log(
                    "Webhook FAILED (terminal poison pill): "
                    f"attempts={last.attempt_count} "
                    f"error={last.last_error!r} "
                    f"feed_files={last.feed_files}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for terminal FAILED (poll {attempt}): "
                f"status={last.status} attempts={last.attempt_count} "
                f"error={last.last_error!r}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        f"Timed out after {timeout_s:.0f}s waiting for FAILED "
        f"event_id={event_id} min_attempts={min_attempts}"
    )
    if last is not None:
        detail += (
            f" (last: status={last.status} attempts={last.attempt_count} "
            f"error={last.last_error!r} feed_files={last.feed_files})"
        )
    raise AssertionError(detail)


DLQ_CURRENT_OUT = datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC)


@dataclass(frozen=True)
class FeedDlqRow:
    id: int
    dlq_id: int
    client_id: str | None
    error_code: str
    detail: str
    absolute_path: str | None
    status: str | None = None


def _map_feed_dlq_row(row: tuple) -> FeedDlqRow:
    return FeedDlqRow(
        id=int(row[0]),
        dlq_id=int(row[1]),
        client_id=None if row[2] is None else str(row[2]),
        error_code=str(row[3]),
        detail=str(row[4]),
        absolute_path=None if row[5] is None else str(row[5]),
        status=None if len(row) < 7 or row[6] is None else str(row[6]),
    )


async def fetch_latest_feed_dlq(
    database_url: str,
    *,
    client_id: str,
    error_code: str | None = None,
) -> FeedDlqRow | None:
    def _query() -> FeedDlqRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, dlq_id, client_id, error_code, detail, absolute_path, status::text
                      FROM ops.feed_dlq
                     WHERE client_id = %s
                       AND (%s::text IS NULL OR error_code = %s)
                       AND "out" = %s
                     ORDER BY version_number DESC
                     LIMIT 1
                    """,
                    (client_id, error_code, error_code, DLQ_CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return _map_feed_dlq_row(row)

    return await asyncio.to_thread(_query)


async def wait_for_feed_dlq(
    database_url: str,
    *,
    client_id: str,
    error_code: str,
    timeout_s: float = 180.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> FeedDlqRow:
    """Poll ops.feed_dlq until a row exists for client_id + error_code."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: FeedDlqRow | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_latest_feed_dlq(database_url, client_id=client_id, error_code=error_code)
        if last is not None:
            if log is not None:
                await log(
                    f"Feed DLQ ready: client_id={client_id} error_code={last.error_code} "
                    f"dlq_id={last.dlq_id} id={last.id} detail={last.detail!r}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for feed DLQ (attempt {attempt}): "
                f"client_id={client_id} error_code={error_code}"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for feed DLQ "
        f"client_id={client_id} error_code={error_code}"
    )


async def fetch_latest_feed_dlq_for_event(
    database_url: str,
    *,
    event_id: str,
    error_code: str | None = None,
) -> FeedDlqRow | None:
    """Latest live DLQ row for a webhook event_id (used when client_id is null, e.g. STAGING_FAILED)."""

    def _query() -> FeedDlqRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, dlq_id, client_id, error_code, detail, absolute_path, status::text
                      FROM ops.feed_dlq
                     WHERE event_id = %s
                       AND (%s::text IS NULL OR error_code = %s)
                       AND "out" = %s
                     ORDER BY version_number DESC
                     LIMIT 1
                    """,
                    (event_id, error_code, error_code, DLQ_CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return _map_feed_dlq_row(row)

    return await asyncio.to_thread(_query)


async def wait_for_feed_dlq_for_event(
    database_url: str,
    *,
    event_id: str,
    error_code: str,
    timeout_s: float = 60.0,
    poll_s: float = 0.5,
    log: LogFn | None = None,
) -> FeedDlqRow:
    """Poll ops.feed_dlq until a row exists for event_id + error_code."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: FeedDlqRow | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_latest_feed_dlq_for_event(
            database_url, event_id=event_id, error_code=error_code
        )
        if last is not None:
            if log is not None:
                await log(
                    f"Feed DLQ ready: event_id={event_id} error_code={last.error_code} "
                    f"dlq_id={last.dlq_id} id={last.id} detail={last.detail!r}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for feed DLQ (attempt {attempt}): "
                f"event_id={event_id} error_code={error_code}"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for feed DLQ "
        f"event_id={event_id} error_code={error_code}"
    )


async def fetch_live_feed_dlq(
    database_url: str,
    *,
    dlq_id: int,
) -> FeedDlqRow | None:
    def _query() -> FeedDlqRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, dlq_id, client_id, error_code, detail, absolute_path, status::text
                      FROM ops.feed_dlq
                     WHERE dlq_id = %s
                       AND "out" = %s
                     ORDER BY version_number DESC
                     LIMIT 1
                    """,
                    (dlq_id, DLQ_CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return _map_feed_dlq_row(row)

    return await asyncio.to_thread(_query)


async def wait_for_live_dlq_status(
    database_url: str,
    *,
    dlq_id: int,
    status: str,
    timeout_s: float = 180.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> FeedDlqRow:
    """Poll until the live feed_dlq version has the expected status."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: FeedDlqRow | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_live_feed_dlq(database_url, dlq_id=dlq_id)
        if last is not None and last.status == status:
            if log is not None:
                await log(f"Live DLQ status ready: dlq_id={dlq_id} status={status}")
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for live DLQ status (attempt {attempt}): "
                f"dlq_id={dlq_id} want={status} got={None if last is None else last.status}"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for feed DLQ dlq_id={dlq_id} "
        f"status={status} (last={None if last is None else last.status})"
    )


@dataclass(frozen=True)
class FeedFileProcessedSnapshot:
    feed_file_id: int
    event_id: str
    client_id: str
    processed_at: datetime | None
    attempt_count: int
    terminal_outcome: str | None = None
    payload_checksum: str | None = None


async def fetch_feed_file_processed(
    database_url: str,
    *,
    event_id: str,
    client_id: str | None = None,
) -> FeedFileProcessedSnapshot | None:
    """Latest feed_file row for event_id (optionally filtered by client_id)."""

    def _query() -> FeedFileProcessedSnapshot | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, event_id, client_id, processed_at, attempt_count,
                           terminal_outcome, payload_checksum
                      FROM ops.feed_file
                     WHERE event_id = %s
                       AND (%s::text IS NULL OR client_id = %s)
                     ORDER BY id DESC
                     LIMIT 1
                    """,
                    (event_id, client_id, client_id),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return FeedFileProcessedSnapshot(
                    feed_file_id=int(row[0]),
                    event_id=str(row[1]),
                    client_id=str(row[2]),
                    processed_at=row[3],
                    attempt_count=int(row[4] or 0),
                    terminal_outcome=str(row[5]) if row[5] is not None else None,
                    payload_checksum=str(row[6]) if row[6] is not None else None,
                )

    return await asyncio.to_thread(_query)


async def wait_for_feed_file_processed(
    database_url: str,
    *,
    event_id: str,
    client_id: str | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 0.5,
    log: LogFn | None = None,
) -> FeedFileProcessedSnapshot:
    """Poll until ETL sets processed_at on the feed_file outbox row for this event."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: FeedFileProcessedSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_feed_file_processed(database_url, event_id=event_id, client_id=client_id)
        if last is not None and last.processed_at is not None:
            if log is not None:
                await log(
                    "Feed file processed: "
                    f"event_id={event_id} feed_file_id={last.feed_file_id} "
                    f"client_id={last.client_id} attempt_count={last.attempt_count} "
                    f"terminal_outcome={last.terminal_outcome}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            detail = (
                "missing"
                if last is None
                else f"processed_at={'set' if last.processed_at else 'null'}"
            )
            await log(
                f"Waiting for feed_file.processed_at (attempt {attempt}): "
                f"event_id={event_id} ({detail})"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for feed_file.processed_at "
        f"event_id={event_id} client_id={client_id or '*'} "
        f"(last={last})"
    )


@dataclass(frozen=True)
class FeedPayloadAppliedRow:
    checksum: str
    checksum_algorithm: str
    feed_file_id: int | None
    client_id: str | None


async def fetch_payload_applied(
    database_url: str,
    *,
    checksum: str,
) -> FeedPayloadAppliedRow | None:
    def _query() -> FeedPayloadAppliedRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT checksum, checksum_algorithm, feed_file_id, client_id
                      FROM ops.feed_payload_applied
                     WHERE checksum = %s
                    """,
                    (checksum,),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return FeedPayloadAppliedRow(
                    checksum=str(row[0]),
                    checksum_algorithm=str(row[1]),
                    feed_file_id=None if row[2] is None else int(row[2]),
                    client_id=None if row[3] is None else str(row[3]),
                )

    return await asyncio.to_thread(_query)


async def count_feed_dlq_for_client(
    database_url: str,
    *,
    client_id: str,
) -> int:
    def _query() -> int:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*)::int
                      FROM ops.feed_dlq
                     WHERE client_id = %s
                    """,
                    (client_id,),
                )
                row = cur.fetchone()
                return int(row[0]) if row is not None else 0

    return await asyncio.to_thread(_query)
