from __future__ import annotations

import pytest

from app.evals.portfolio_probe import (
    PortfolioSnapshot,
    wait_for_portfolio,
    wait_for_run_portfolio,
)


def test_portfolio_snapshot_ready() -> None:
    assert PortfolioSnapshot(1, 1, 2, 3, 2).ready is True
    assert PortfolioSnapshot(0, 1, 1, 1, 1).ready is False
    assert PortfolioSnapshot(1, 1, 2, 3, 2).meets(accounts=2, holdings=3, securities=2)
    assert not PortfolioSnapshot(1, 1, 1, 3, 2).meets(accounts=2, holdings=3, securities=2)


@pytest.mark.asyncio
async def test_wait_for_portfolio_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, **_kwargs) -> PortfolioSnapshot:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return PortfolioSnapshot(0, 0, 0, 0, 0)
        return PortfolioSnapshot(1, 1, 2, 3, 2)

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_portfolio_snapshot", fake_fetch)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    snapshot = await wait_for_portfolio(
        "postgresql://example",
        client_id="CLT-abc-1",
        advisor_id="ADV-abc-1",
        account_ids=["ACC-abc-1-0"],
        cusips=["AAAA11111", "BBBB22222"],
        expected_accounts=2,
        expected_holdings=3,
        expected_securities=2,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert snapshot.ready
    assert any("Portfolio ready" in line for line in logs)


@pytest.mark.asyncio
async def test_wait_for_portfolio_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def always_empty(database_url: str, **_kwargs) -> PortfolioSnapshot:
        del database_url
        return PortfolioSnapshot(0, 0, 0, 0, 0)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_portfolio_snapshot", always_empty)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    with pytest.raises(AssertionError, match="Timed out"):
        await wait_for_portfolio(
            "postgresql://example",
            client_id="CLT-abc-1",
            advisor_id="ADV-abc-1",
            timeout_s=0.05,
            poll_s=0.01,
        )


@pytest.mark.asyncio
async def test_wait_for_run_portfolio_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, *, run_id: str) -> PortfolioSnapshot:
        del database_url, run_id
        calls["n"] += 1
        if calls["n"] < 2:
            return PortfolioSnapshot(0, 0, 0, 0, 0)
        return PortfolioSnapshot(10, 10, 15, 20, 12)

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr(
        "app.evals.portfolio_probe.fetch_run_portfolio_snapshot", fake_fetch
    )
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    snapshot = await wait_for_run_portfolio(
        "postgresql://example",
        run_id="abc123",
        expected_clients=10,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert snapshot.clients == 10
    assert any("Load portfolio ready" in line for line in logs)


async def _noop_sleep(_: float) -> None:
    return None
