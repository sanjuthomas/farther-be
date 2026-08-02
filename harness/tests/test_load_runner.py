from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

from app.evals.ops_probe import StagerSnapshot
from app.evals.portfolio_probe import PortfolioSnapshot
from app.load_runner import LoadTestRunner, _scaled_timeout_s


def test_scaled_timeout() -> None:
    assert _scaled_timeout_s(10, base_s=120, per_client_s=0.25, cap_s=1800) == 120
    assert _scaled_timeout_s(1000, base_s=120, per_client_s=0.25, cap_s=1800) == 250
    assert _scaled_timeout_s(50_000, base_s=120, per_client_s=0.25, cap_s=1800) == 1800


@pytest.mark.asyncio
@respx.mock
async def test_load_runner_logs_stage_durations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    respx.post("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio").mock(
        return_value=httpx.Response(
            202, json={"event_id": "evt-load", "status": "accepted", "message": None}
        )
    )
    recorded = datetime(2026, 8, 2, 12, 0, 0, tzinfo=timezone.utc)

    async def immediate_stager(*_args, **_kwargs) -> StagerSnapshot:
        return StagerSnapshot(
            3,
            True,
            recorded_at=recorded,
            claimed_at=recorded + timedelta(seconds=2.5),
            processed_at=recorded + timedelta(seconds=2.8),
        )

    async def immediate_portfolio(*_args, **_kwargs) -> PortfolioSnapshot:
        return PortfolioSnapshot(3, 3, 4, 6, 5)

    monkeypatch.setattr("app.load_runner.wait_for_stager", immediate_stager)
    monkeypatch.setattr("app.load_runner.wait_for_run_portfolio", immediate_portfolio)

    runner = LoadTestRunner(
        access_token="token",
        ingest_api_base_url="http://ingest-api:8080",
        output_dir=tmp_path,
        portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
        ops_database_url="postgresql://farther:farther@postgres:5432/farther_ops",
        client_count=3,
    )
    events = [event async for event in runner.run()]
    messages = [
        event.payload["message"] for event in events if event.type == "log"
    ]
    assert any("Load stage generate:" in message for message in messages)
    assert any("Load stage webhook:" in message for message in messages)
    assert any(
        "Load stage stager:" in message and "claim=" in message and "process=" in message
        for message in messages
    )
    assert any("Load stage portfolio:" in message for message in messages)
    assert any(
        "Load duration:" in message and "for N=3" in message for message in messages
    )
    done = next(event for event in events if event.type == "done")
    assert done.payload["ok"] is True


def test_load_runner_rejects_invalid_count(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        LoadTestRunner(
            access_token="token",
            ingest_api_base_url="http://ingest-api:8080",
            output_dir=tmp_path,
            portfolio_database_url="postgresql://farther:farther@postgres:5432/farther",
            client_count=0,
        )
