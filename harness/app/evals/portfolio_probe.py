from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import psycopg

LogFn = Callable[[str], Awaitable[None]]

CURRENT_OUT = "9999-12-31 23:59:59+00"


@dataclass(frozen=True)
class PortfolioSnapshot:
    advisors: int
    clients: int
    accounts: int
    holdings: int
    securities: int

    @property
    def ready(self) -> bool:
        return (
            self.advisors >= 1
            and self.clients >= 1
            and self.accounts >= 1
            and self.holdings >= 1
            and self.securities >= 1
        )

    def meets(
        self,
        *,
        accounts: int,
        holdings: int,
        securities: int,
    ) -> bool:
        return (
            self.ready
            and self.accounts >= accounts
            and self.holdings >= holdings
            and self.securities >= securities
        )


async def fetch_portfolio_snapshot(
    database_url: str,
    *,
    client_id: str,
    advisor_id: str,
    account_ids: Sequence[str] | None = None,
    cusips: Sequence[str] | None = None,
) -> PortfolioSnapshot:
    def _query() -> PortfolioSnapshot:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                account_filter = list(account_ids) if account_ids else None
                cusip_filter = list(cusips) if cusips else None
                cur.execute(
                    """
                    SELECT
                      (SELECT COUNT(*)::int
                         FROM portfolio.advisor
                        WHERE advisor_id = %s AND "out" = %s::timestamptz),
                      (SELECT COUNT(*)::int
                         FROM portfolio.client
                        WHERE client_id = %s AND "out" = %s::timestamptz),
                      (SELECT COUNT(*)::int
                         FROM portfolio.account
                        WHERE client_id = %s
                          AND "out" = %s::timestamptz
                          AND (%s::text[] IS NULL OR account_id = ANY(%s::text[]))),
                      (SELECT COUNT(*)::int
                         FROM portfolio.holding h
                         JOIN portfolio.account a
                           ON a.account_id = h.account_id
                          AND a."out" = %s::timestamptz
                        WHERE a.client_id = %s
                          AND h."out" = %s::timestamptz
                          AND (%s::text[] IS NULL OR a.account_id = ANY(%s::text[]))),
                      (SELECT COUNT(DISTINCT s.security_id)::int
                         FROM portfolio.security s
                         JOIN portfolio.holding h
                           ON h.security_id = s.security_id
                          AND h."out" = %s::timestamptz
                         JOIN portfolio.account a
                           ON a.account_id = h.account_id
                          AND a."out" = %s::timestamptz
                        WHERE a.client_id = %s
                          AND s."out" = %s::timestamptz
                          AND (%s::text[] IS NULL OR a.account_id = ANY(%s::text[]))
                          AND (%s::text[] IS NULL OR s.cusip = ANY(%s::text[])))
                    """,
                    (
                        advisor_id,
                        CURRENT_OUT,
                        client_id,
                        CURRENT_OUT,
                        client_id,
                        CURRENT_OUT,
                        account_filter,
                        account_filter,
                        CURRENT_OUT,
                        client_id,
                        CURRENT_OUT,
                        account_filter,
                        account_filter,
                        CURRENT_OUT,
                        CURRENT_OUT,
                        client_id,
                        CURRENT_OUT,
                        account_filter,
                        account_filter,
                        cusip_filter,
                        cusip_filter,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    return PortfolioSnapshot(0, 0, 0, 0, 0)
                return PortfolioSnapshot(*row)

    return await asyncio.to_thread(_query)


async def wait_for_portfolio(
    database_url: str,
    *,
    client_id: str,
    advisor_id: str,
    account_ids: Sequence[str] | None = None,
    cusips: Sequence[str] | None = None,
    expected_accounts: int = 1,
    expected_holdings: int = 1,
    expected_securities: int = 1,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> PortfolioSnapshot:
    """Poll until current advisor/client/account/holding/security rows exist for this feed."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: PortfolioSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_portfolio_snapshot(
            database_url,
            client_id=client_id,
            advisor_id=advisor_id,
            account_ids=account_ids,
            cusips=cusips,
        )
        if last.meets(
            accounts=expected_accounts,
            holdings=expected_holdings,
            securities=expected_securities,
        ):
            if log is not None:
                await log(
                    "Portfolio ready: "
                    f"advisor={last.advisors} client={last.clients} "
                    f"accounts={last.accounts} holdings={last.holdings} "
                    f"securities={last.securities}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for portfolio (attempt {attempt}): "
                f"advisor={last.advisors} client={last.clients} "
                f"accounts={last.accounts} holdings={last.holdings} "
                f"securities={last.securities}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        f"Timed out after {timeout_s:.0f}s waiting for portfolio rows "
        f"client_id={client_id} advisor_id={advisor_id}"
    )
    if account_ids is not None:
        detail += f" account_ids={list(account_ids)}"
    if cusips is not None:
        detail += f" cusips={list(cusips)}"
    if last is not None:
        detail += (
            f" (last: advisor={last.advisors} client={last.clients} "
            f"accounts={last.accounts} holdings={last.holdings} "
            f"securities={last.securities})"
        )
    raise AssertionError(detail)


async def fetch_run_portfolio_snapshot(
    database_url: str,
    *,
    run_id: str,
) -> PortfolioSnapshot:
    """Count current portfolio rows belonging to a unique load/e2e run_id prefix."""
    client_prefix = f"CLT-{run_id}-"
    advisor_prefix = f"ADV-{run_id}-"
    account_prefix = f"ACC-{run_id}-"

    def _query() -> PortfolioSnapshot:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                      (SELECT COUNT(*)::int
                         FROM portfolio.advisor
                        WHERE advisor_id LIKE %s AND "out" = %s::timestamptz),
                      (SELECT COUNT(*)::int
                         FROM portfolio.client
                        WHERE client_id LIKE %s AND "out" = %s::timestamptz),
                      (SELECT COUNT(*)::int
                         FROM portfolio.account
                        WHERE account_id LIKE %s AND "out" = %s::timestamptz),
                      (SELECT COUNT(*)::int
                         FROM portfolio.holding h
                         JOIN portfolio.account a
                           ON a.account_id = h.account_id
                          AND a."out" = %s::timestamptz
                        WHERE a.account_id LIKE %s
                          AND h."out" = %s::timestamptz),
                      (SELECT COUNT(DISTINCT s.security_id)::int
                         FROM portfolio.security s
                         JOIN portfolio.holding h
                           ON h.security_id = s.security_id
                          AND h."out" = %s::timestamptz
                         JOIN portfolio.account a
                           ON a.account_id = h.account_id
                          AND a."out" = %s::timestamptz
                        WHERE a.account_id LIKE %s
                          AND s."out" = %s::timestamptz)
                    """,
                    (
                        f"{advisor_prefix}%",
                        CURRENT_OUT,
                        f"{client_prefix}%",
                        CURRENT_OUT,
                        f"{account_prefix}%",
                        CURRENT_OUT,
                        CURRENT_OUT,
                        f"{account_prefix}%",
                        CURRENT_OUT,
                        CURRENT_OUT,
                        CURRENT_OUT,
                        f"{account_prefix}%",
                        CURRENT_OUT,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    return PortfolioSnapshot(0, 0, 0, 0, 0)
                return PortfolioSnapshot(*row)

    return await asyncio.to_thread(_query)


async def wait_for_run_portfolio(
    database_url: str,
    *,
    run_id: str,
    expected_clients: int,
    timeout_s: float = 600.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> PortfolioSnapshot:
    """Poll until all clients for a run_id have current portfolio rows."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: PortfolioSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_run_portfolio_snapshot(database_url, run_id=run_id)
        if (
            last.clients >= expected_clients
            and last.advisors >= 1
            and last.accounts >= expected_clients
            and last.holdings >= expected_clients
            and last.securities >= 1
        ):
            if log is not None:
                await log(
                    "Load portfolio ready: "
                    f"advisor={last.advisors} client={last.clients}/{expected_clients} "
                    f"accounts={last.accounts} holdings={last.holdings} "
                    f"securities={last.securities}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for load portfolio (attempt {attempt}): "
                f"advisor={last.advisors} client={last.clients}/{expected_clients} "
                f"accounts={last.accounts} holdings={last.holdings} "
                f"securities={last.securities}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        f"Timed out after {timeout_s:.0f}s waiting for load portfolio "
        f"run_id={run_id} expected_clients={expected_clients}"
    )
    if last is not None:
        detail += (
            f" (last: advisor={last.advisors} client={last.clients} "
            f"accounts={last.accounts} holdings={last.holdings} "
            f"securities={last.securities})"
        )
    raise AssertionError(detail)
