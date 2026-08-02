from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from app.evals.ops_probe import StagerSnapshot
from app.evals.portfolio_probe import PortfolioSnapshot
from app.stress_runner import StressTestRunner


@pytest.mark.asyncio
@respx.mock
async def test_stress_runner_posts_zips_with_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        side_effect=[
            httpx.Response(
                202, json={"event_id": "evt-1", "status": "accepted", "message": None}
            ),
            httpx.Response(
                202, json={"event_id": "evt-2", "status": "accepted", "message": None}
            ),
        ]
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)
    sleep_calls: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            2,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=1.0),
            processed_at=recorded + timedelta(seconds=1.5),
        )

    async def immediate_portfolio(*_args, **_kwargs) -> PortfolioSnapshot:
        return PortfolioSnapshot(2, 2, 3, 4, 3)

    monkeypatch.setattr("app.stress_runner.asyncio.sleep", fake_sleep)
    monkeypatch.setattr("app.stress_runner.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.stress_runner.wait_for_run_portfolio", immediate_portfolio)

    runner = StressTestRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        client_count=2,
        zip_count=2,
        webhook_gap_s=0.1,
    )
    events = [event async for event in runner.run()]
    messages = [event.payload["message"] for event in events if event.type == "log"]

    assert sleep_calls == [0.1]
    assert any("Stress start:" in message and "zip_count=2" in message for message in messages)
    assert any("Webhook zip 1/2" in message for message in messages)
    assert any("Webhook zip 2/2" in message for message in messages)
    assert any("Stress stage webhook burst:" in message for message in messages)
    assert any("Stress duration:" in message for message in messages)
    done = next(event for event in events if event.type == "done")
    assert done.payload["ok"] is True


def test_stress_runner_rejects_invalid_counts(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="client_count"):
        StressTestRunner(
            access_token="token",
            ingest_api_base_url="http://ingest-api:8080",
            output_dir=tmp_path,
            portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
            client_count=0,
            zip_count=3,
        )
    with pytest.raises(ValueError, match="zip_count"):
        StressTestRunner(
            access_token="token",
            ingest_api_base_url="http://ingest-api:8080",
            output_dir=tmp_path,
            portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
            client_count=100,
            zip_count=0,
        )
