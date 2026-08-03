from __future__ import annotations

from datetime import date

import pytest

from app.evals.portfolio_probe import (
    CurrentClient,
    EntityVersion,
    PortfolioSnapshot,
    PortfolioVersionSnapshot,
    ViewHoldingRow,
    _day_scoped_entity_version_from_rows,
    wait_for_account_holdings,
    wait_for_current_client,
    wait_for_portfolio,
    wait_for_portfolio_versions,
    wait_for_run_portfolio,
    wait_for_view_holdings,
)


def test_portfolio_snapshot_ready() -> None:
    assert PortfolioSnapshot(1, 1, 2, 3, 2).ready is True
    assert PortfolioSnapshot(0, 1, 1, 1, 1).ready is False
    assert PortfolioSnapshot(1, 1, 2, 3, 2).meets(accounts=2, holdings=3, securities=2)
    assert not PortfolioSnapshot(1, 1, 1, 3, 2).meets(accounts=2, holdings=3, securities=2)


def test_day_scoped_entity_version_from_rows() -> None:
    d1 = date(2026, 8, 1)
    d2 = date(2026, 8, 2)
    # Two days, v1 each → current=1, closed=1
    assert _day_scoped_entity_version_from_rows([(d1, 1), (d2, 1)]) == EntityVersion(1, 1)
    # Same-day correction → current=2, closed=1
    assert _day_scoped_entity_version_from_rows([(d1, 1), (d1, 2)]) == EntityVersion(2, 1)
    # Sold on latest account day → current=0, closed=historical count
    assert _day_scoped_entity_version_from_rows([(d1, 1)], current_as_of=d2) == EntityVersion(0, 1)
    assert _day_scoped_entity_version_from_rows([]) == EntityVersion(0, 0)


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


def test_portfolio_version_snapshot_ready() -> None:
    ready = PortfolioVersionSnapshot(
        advisor=EntityVersion(2, 1),
        client=EntityVersion(2, 1),
        accounts=(EntityVersion(2, 1), EntityVersion(2, 1)),
        securities=(EntityVersion(2, 1),),
        holdings=(EntityVersion(2, 1), EntityVersion(2, 1)),
    )
    assert ready.ready(
        min_version=2,
        expected_accounts=2,
        expected_securities=1,
        expected_holdings=2,
    )
    assert not ready.ready(
        min_version=2,
        expected_accounts=2,
        expected_securities=1,
        expected_holdings=3,
    )
    # Day-scoped across days: current stays 1 while closed grows.
    cross_day = PortfolioVersionSnapshot(
        advisor=EntityVersion(2, 1),
        client=EntityVersion(2, 1),
        accounts=(EntityVersion(1, 1), EntityVersion(1, 1)),
        securities=(EntityVersion(2, 1),),
        holdings=(EntityVersion(1, 1), EntityVersion(1, 1)),
    )
    assert cross_day.ready(
        min_version=2,
        expected_accounts=2,
        expected_securities=1,
        expected_holdings=2,
    )
    assert not EntityVersion(2, 0).ready(min_version=2)
    assert EntityVersion(1, 0).ready(min_version=1)
    assert EntityVersion(1, 1).day_scoped_ready(min_version=2)
    assert not EntityVersion(0, 2).day_scoped_ready(min_version=2)


@pytest.mark.asyncio
async def test_wait_for_portfolio_versions_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, **_kwargs) -> PortfolioVersionSnapshot:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return PortfolioVersionSnapshot(
                advisor=EntityVersion(1, 0),
                client=EntityVersion(1, 0),
                accounts=(EntityVersion(1, 0),),
                securities=(EntityVersion(1, 0),),
                holdings=(EntityVersion(1, 0),),
            )
        return PortfolioVersionSnapshot(
            advisor=EntityVersion(2, 1),
            client=EntityVersion(2, 1),
            accounts=(EntityVersion(2, 1),),
            securities=(EntityVersion(2, 1),),
            holdings=(EntityVersion(2, 1),),
        )

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_portfolio_version_snapshot", fake_fetch)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    snapshot = await wait_for_portfolio_versions(
        "postgresql://example",
        advisor_id="ADV-abc-1",
        client_id="CLT-abc-1",
        account_ids=["ACC-abc-1-0"],
        cusips=["AAAA11111"],
        expected_holdings=1,
        min_version=2,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert snapshot.client.current_version == 2
    assert snapshot.advisor.closed_versions == 1
    assert any("Entity versions ready" in line for line in logs)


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

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_run_portfolio_snapshot", fake_fetch)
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


@pytest.mark.asyncio
async def test_wait_for_current_client_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, **_kwargs) -> CurrentClient | None:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return CurrentClient("CLT-1", "Ada", "Lovelace", "old@example.com", 1, "ADV-1")
        return CurrentClient("CLT-1", "Ada", "King", "new@example.com", 2, "ADV-1")

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_current_client", fake_fetch)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    client = await wait_for_current_client(
        "postgresql://example",
        client_id="CLT-1",
        first_name="Ada",
        last_name="King",
        email="new@example.com",
        min_version=2,
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert client.last_name == "King"
    assert client.email == "new@example.com"
    assert any("Client profile ready" in line for line in logs)


@pytest.mark.asyncio
async def test_wait_for_account_holdings_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_cusips(database_url: str, **_kwargs) -> set[str]:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return {"AAAA11111"}
        return {"AAAA11111", "BBBB22222"}

    async def fake_version(database_url: str, **_kwargs) -> EntityVersion:
        del database_url
        return EntityVersion(2, 1)

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_current_holding_cusips", fake_cusips)
    monkeypatch.setattr("app.evals.portfolio_probe.fetch_holding_version", fake_version)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    current = await wait_for_account_holdings(
        "postgresql://example",
        account_id="ACC-1",
        expected_current_cusips={"AAAA11111", "BBBB22222"},
        min_versions={"AAAA11111": 2},
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert current == {"AAAA11111", "BBBB22222"}
    assert any("Account holdings ready" in line for line in logs)


@pytest.mark.asyncio
async def test_wait_for_view_holdings_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    logs: list[str] = []

    async def fake_fetch(database_url: str, **kwargs) -> list[ViewHoldingRow]:
        del database_url
        calls["n"] += 1
        if calls["n"] < 2:
            return []
        return [
            ViewHoldingRow(
                client_id=kwargs["client_id"],
                as_of_date=date(2026, 8, 2),
                account_id="ACC-1",
                cusip="AAAA11111",
                quantity=10.0,
                cash_balance=1000.0,
                market_value=2550.0,
            )
        ]

    async def capture(message: str) -> None:
        logs.append(message)

    monkeypatch.setattr("app.evals.portfolio_probe.fetch_view_holdings", fake_fetch)
    monkeypatch.setattr("app.evals.portfolio_probe.asyncio.sleep", _noop_sleep)

    rows = await wait_for_view_holdings(
        "postgresql://example",
        client_id="CLT-1",
        as_of_date="2026-08-02",
        expected_keys={("ACC-1", "AAAA11111")},
        expected_count=1,
        expected_quantities={("ACC-1", "AAAA11111"): 10.0},
        timeout_s=5,
        poll_s=0.01,
        log=capture,
    )
    assert len(rows) == 1
    assert any("View holdings ready" in line for line in logs)


async def _noop_sleep(_: float) -> None:
    return None
