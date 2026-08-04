from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.evals.ops_probe import (
    FeedDlqRow,
    derive_ops_database_url,
    fetch_latest_feed_dlq_for_event,
    wait_for_feed_dlq_for_event,
)


def test_derive_ops_database_url_same_database() -> None:
    assert (
        derive_ops_database_url("postgresql://farther:farther@postgres:5432/farther")
        == "postgresql://farther:farther@postgres:5432/farther"
    )


async def _noop_sleep(_seconds: float) -> None:
    return None


@pytest.mark.asyncio
async def test_fetch_latest_feed_dlq_for_event_maps_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = MagicMock()
    cursor.fetchone.return_value = (
        42,
        7,
        None,
        "STAGING_FAILED",
        "Checksum mismatch",
        "/farther-feed/landing/a.zip",
        "NEW",
    )
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = None

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = None

    monkeypatch.setattr("app.evals.ops_probe.psycopg.connect", lambda *_a, **_k: conn)

    row = await fetch_latest_feed_dlq_for_event(
        "postgresql://example",
        event_id="evt-1",
        error_code="STAGING_FAILED",
    )
    assert row == FeedDlqRow(
        id=42,
        dlq_id=7,
        client_id=None,
        error_code="STAGING_FAILED",
        detail="Checksum mismatch",
        absolute_path="/farther-feed/landing/a.zip",
        status="NEW",
    )
    cursor.execute.assert_called_once()
    args = cursor.execute.call_args.args[1]
    assert args[0] == "evt-1"
    assert args[1] == "STAGING_FAILED"
    assert args[2] == "STAGING_FAILED"


@pytest.mark.asyncio
async def test_fetch_latest_feed_dlq_for_event_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    cursor.__enter__.return_value = cursor
    cursor.__exit__.return_value = None

    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__.return_value = conn
    conn.__exit__.return_value = None

    monkeypatch.setattr("app.evals.ops_probe.psycopg.connect", lambda *_a, **_k: conn)

    row = await fetch_latest_feed_dlq_for_event("postgresql://example", event_id="missing")
    assert row is None


@pytest.mark.asyncio
async def test_wait_for_feed_dlq_for_event_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, **_kwargs) -> FeedDlqRow | None:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return None
        return FeedDlqRow(
            id=7,
            dlq_id=7,
            client_id=None,
            error_code="STAGING_FAILED",
            detail="escape",
            absolute_path="/x.zip",
            status="NEW",
        )

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.ops_probe.fetch_latest_feed_dlq_for_event", fake_fetch)
    monkeypatch.setattr("app.evals.ops_probe.asyncio.sleep", _noop_sleep)

    row = await wait_for_feed_dlq_for_event(
        "postgresql://example",
        event_id="evt-1",
        error_code="STAGING_FAILED",
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert row.id == 7
    assert any("Feed DLQ ready" in line for line in logs)
    assert any("Waiting for feed DLQ" in line for line in logs)


@pytest.mark.asyncio
async def test_wait_for_feed_dlq_for_event_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def always_none(database_url: str, **_kwargs) -> FeedDlqRow | None:
        del database_url
        return None

    monkeypatch.setattr("app.evals.ops_probe.fetch_latest_feed_dlq_for_event", always_none)
    monkeypatch.setattr("app.evals.ops_probe.asyncio.sleep", _noop_sleep)

    with pytest.raises(AssertionError, match="Timed out"):
        await wait_for_feed_dlq_for_event(
            "postgresql://example",
            event_id="evt-1",
            error_code="STAGING_FAILED",
            timeout_s=0.01,
            poll_s=0.01,
        )
