from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.evals.ops_probe import (
    FailedWebhookSnapshot,
    StagerSnapshot,
    derive_ops_database_url,
    wait_for_stager,
    wait_for_webhook_failed,
)


def test_derive_ops_database_url() -> None:
    assert (
        derive_ops_database_url("postgresql://farther:farther@postgres:5432/farther")
        == "postgresql://farther:farther@postgres:5432/farther_ops"
    )
    assert (
        derive_ops_database_url(
            "postgresql://farther:farther@postgres:5432/farther_ops"
        )
        == "postgresql://farther:farther@postgres:5432/farther_ops"
    )


def test_derive_ops_database_url_rejects_unknown() -> None:
    with pytest.raises(ValueError, match="OPS_DATABASE_URL"):
        derive_ops_database_url("postgresql://farther:farther@postgres:5432/other")


def test_stager_snapshot_ready_and_durations() -> None:
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    claimed = recorded + timedelta(seconds=5.1)
    processed = claimed + timedelta(seconds=0.05)
    snap = StagerSnapshot(
        feed_files=1,
        webhook_processed=True,
        recorded_at=recorded,
        claimed_at=claimed,
        processed_at=processed,
    )
    assert snap.ready(expected_files=1)
    assert snap.claim_s == pytest.approx(5.1)
    assert snap.process_s == pytest.approx(0.05)
    assert snap.stager_s == pytest.approx(5.15)
    assert not StagerSnapshot(1, True).ready(expected_files=1)
    assert not StagerSnapshot(0, True, recorded, claimed, processed).ready(
        expected_files=1
    )


@pytest.mark.asyncio
async def test_wait_for_stager_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    logs: list[str] = []
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    claimed = recorded + timedelta(seconds=4.0)
    processed = claimed + timedelta(milliseconds=20)

    async def fake_fetch(database_url: str, **_kwargs) -> StagerSnapshot:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return StagerSnapshot(0, False)
        return StagerSnapshot(
            1,
            True,
            recorded_at=recorded,
            claimed_at=claimed,
            processed_at=processed,
        )

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.ops_probe.fetch_stager_snapshot", fake_fetch)
    monkeypatch.setattr("app.evals.ops_probe.asyncio.sleep", _noop_sleep)

    snap = await wait_for_stager(
        "postgresql://example",
        event_id="evt-1",
        client_id="CLT-abc-1",
        expected_files=1,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert snap.ready(expected_files=1)
    assert any("claim=4.00s process=0.02s" in line for line in logs)


@pytest.mark.asyncio
async def test_wait_for_stager_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def always_empty(database_url: str, **_kwargs) -> StagerSnapshot:
        del database_url
        return StagerSnapshot(0, False)

    monkeypatch.setattr("app.evals.ops_probe.fetch_stager_snapshot", always_empty)
    monkeypatch.setattr("app.evals.ops_probe.asyncio.sleep", _noop_sleep)

    with pytest.raises(AssertionError, match="Timed out"):
        await wait_for_stager(
            "postgresql://example",
            event_id="evt-1",
            client_id="CLT-abc-1",
            timeout_s=0.05,
            poll_s=0.01,
        )


def test_failed_webhook_snapshot_ready() -> None:
    failed_at = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    assert FailedWebhookSnapshot("FAILED", 3, "escapes", failed_at, 0).ready(
        min_attempts=3
    )
    assert not FailedWebhookSnapshot("FAILED", 2, "escapes", failed_at, 0).ready(
        min_attempts=3
    )
    assert not FailedWebhookSnapshot("ACCEPTED", 3, "escapes", failed_at, 0).ready(
        min_attempts=3
    )
    assert not FailedWebhookSnapshot("FAILED", 3, "escapes", failed_at, 1).ready(
        min_attempts=3
    )


@pytest.mark.asyncio
async def test_wait_for_webhook_failed_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    logs: list[str] = []
    failed_at = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def fake_fetch(database_url: str, **_kwargs) -> FailedWebhookSnapshot:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return FailedWebhookSnapshot("ACCEPTED", 1, "escapes", None, 0)
        return FailedWebhookSnapshot("FAILED", 3, "escapes", failed_at, 0)

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr(
        "app.evals.ops_probe.fetch_failed_webhook_snapshot", fake_fetch
    )
    monkeypatch.setattr("app.evals.ops_probe.asyncio.sleep", _noop_sleep)

    snap = await wait_for_webhook_failed(
        "postgresql://example",
        event_id="evt-poison",
        min_attempts=3,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert snap.status == "FAILED"
    assert snap.attempt_count == 3
    assert any("terminal poison pill" in line for line in logs)


async def _noop_sleep(_: float) -> None:
    return None
