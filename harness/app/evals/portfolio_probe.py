from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

LogFn = Callable[[str], Awaitable[None]]

CURRENT_OUT = "9999-12-31 23:59:59+00"


@dataclass(frozen=True)
class ViewHoldingRow:
    client_id: str
    as_of_date: date
    account_id: str
    cusip: str
    quantity: float
    cash_balance: float
    market_value: float


def _as_float(value: object) -> float:
    if isinstance(value, Decimal):
        return float(value)
    return float(value)  # type: ignore[arg-type]


async def fetch_view_holdings(
    database_url: str,
    *,
    client_id: str,
    as_of_date: str | date,
) -> list[ViewHoldingRow]:
    """Rows from portfolio.v_client_holding for one client feed day."""

    def _query() -> list[ViewHoldingRow]:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT client_id, as_of_date, account_id, cusip,
                           quantity, cash_balance, market_value
                      FROM portfolio.v_client_holding
                     WHERE client_id = %s
                       AND as_of_date = %s::date
                     ORDER BY account_id, cusip
                    """,
                    (client_id, str(as_of_date)),
                )
                rows: list[ViewHoldingRow] = []
                for row in cur.fetchall():
                    rows.append(
                        ViewHoldingRow(
                            client_id=str(row[0]),
                            as_of_date=row[1]
                            if isinstance(row[1], date)
                            else date.fromisoformat(str(row[1])),
                            account_id=str(row[2]),
                            cusip=str(row[3]),
                            quantity=_as_float(row[4]),
                            cash_balance=_as_float(row[5]),
                            market_value=_as_float(row[6]),
                        )
                    )
                return rows

    return await asyncio.to_thread(_query)


async def wait_for_view_holdings(
    database_url: str,
    *,
    client_id: str,
    as_of_date: str | date,
    expected_keys: set[tuple[str, str]] | None = None,
    expected_count: int | None = None,
    expected_quantities: dict[tuple[str, str], float] | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> list[ViewHoldingRow]:
    """Poll v_client_holding until row keys (and optional qty/count) match."""
    if expected_keys is None and expected_count is None:
        raise ValueError("expected_keys or expected_count is required")
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: list[ViewHoldingRow] = []
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_view_holdings(database_url, client_id=client_id, as_of_date=as_of_date)
        keys = {(row.account_id, row.cusip) for row in last}
        count_ok = expected_count is None or len(last) == expected_count
        keys_ok = expected_keys is None or keys == expected_keys
        qty_ok = True
        if expected_quantities is not None:
            by_key = {(row.account_id, row.cusip): row.quantity for row in last}
            for key, want in expected_quantities.items():
                got = by_key.get(key)
                if got is None or abs(got - want) > 0.001:
                    qty_ok = False
                    break
        # No duplicate (account_id, cusip) pairs
        dup_ok = len(keys) == len(last)
        if count_ok and keys_ok and qty_ok and dup_ok:
            if log is not None:
                await log(
                    f"View holdings ready: client_id={client_id} as_of={as_of_date} "
                    f"rows={len(last)} keys={sorted(keys)}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for view holdings (attempt {attempt}): "
                f"got_n={len(last)} keys={sorted(keys)} "
                f"want_n={expected_count} want_keys="
                f"{sorted(expected_keys) if expected_keys is not None else None}"
            )
        await asyncio.sleep(poll_s)

    keys = {(row.account_id, row.cusip) for row in last}
    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for view holdings "
        f"client_id={client_id} as_of={as_of_date} "
        f"got_n={len(last)} keys={sorted(keys)} "
        f"want_n={expected_count} want_keys="
        f"{sorted(expected_keys) if expected_keys is not None else None}"
    )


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
                         FROM (
                           SELECT DISTINCT ON (account_id) account_id
                             FROM portfolio.account
                            WHERE client_id = %s
                              AND (%s::text[] IS NULL OR account_id = ANY(%s::text[]))
                            ORDER BY account_id, as_of_date DESC, version_number DESC
                         ) latest_accounts),
                      (SELECT COUNT(*)::int
                         FROM (
                           SELECT DISTINCT ON (h.account_id, h.security_id)
                                  h.account_id, h.security_id
                             FROM portfolio.holding h
                             JOIN (
                               SELECT DISTINCT ON (account_id) account_id, as_of_date, "in"
                                 FROM portfolio.account
                                WHERE client_id = %s
                                  AND (%s::text[] IS NULL OR account_id = ANY(%s::text[]))
                                ORDER BY account_id, as_of_date DESC, version_number DESC
                             ) a
                               ON a.account_id = h.account_id
                              AND h.as_of_date = a.as_of_date
                              AND h."in" = a."in"
                            ORDER BY h.account_id, h.security_id, h.version_number DESC
                         ) latest_holdings),
                      (SELECT COUNT(DISTINCT s.security_id)::int
                         FROM portfolio.security s
                         JOIN (
                           SELECT DISTINCT ON (h.account_id, h.security_id)
                                  h.security_id
                             FROM portfolio.holding h
                             JOIN (
                               SELECT DISTINCT ON (account_id) account_id, as_of_date, "in"
                                 FROM portfolio.account
                                WHERE client_id = %s
                                  AND (%s::text[] IS NULL OR account_id = ANY(%s::text[]))
                                ORDER BY account_id, as_of_date DESC, version_number DESC
                             ) a
                               ON a.account_id = h.account_id
                              AND h.as_of_date = a.as_of_date
                              AND h."in" = a."in"
                            ORDER BY h.account_id, h.security_id, h.version_number DESC
                         ) lh
                           ON lh.security_id = s.security_id
                        WHERE s."out" = %s::timestamptz
                          AND (%s::text[] IS NULL OR s.cusip = ANY(%s::text[])))
                    """,
                    (
                        advisor_id,
                        CURRENT_OUT,
                        client_id,
                        CURRENT_OUT,
                        client_id,
                        account_filter,
                        account_filter,
                        client_id,
                        account_filter,
                        account_filter,
                        client_id,
                        account_filter,
                        account_filter,
                        CURRENT_OUT,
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


@dataclass(frozen=True)
class EntityVersion:
    """Version counts for one business key.

    SCD2 entities (advisor/client/security): current_version is the open row's
    version_number; closed_versions counts rows with a closed ``out``.

    Day-scoped entities (account/holding): current_version is the latest row's
    version_number (latest as_of_date, then max version that day), or 0 when
    absent on the latest account day; closed_versions counts all other rows.
    """

    current_version: int
    closed_versions: int

    def total(self) -> int:
        return self.current_version + self.closed_versions

    def ready(self, *, min_version: int) -> bool:
        """SCD2 readiness: open version >= min and enough closed priors."""
        return self.current_version >= min_version and self.closed_versions >= max(
            0, min_version - 1
        )

    def day_scoped_ready(self, *, min_version: int) -> bool:
        """Day-scoped readiness: present (current >= 1) and total rows written >= min."""
        return self.current_version >= 1 and self.total() >= min_version


@dataclass(frozen=True)
class PortfolioVersionSnapshot:
    """Version readiness for all portfolio entities from one client feed."""

    advisor: EntityVersion
    client: EntityVersion
    accounts: tuple[EntityVersion, ...]
    securities: tuple[EntityVersion, ...]
    holdings: tuple[EntityVersion, ...]

    def ready(
        self,
        *,
        min_version: int,
        expected_accounts: int,
        expected_securities: int,
        expected_holdings: int,
    ) -> bool:
        if not self.advisor.ready(min_version=min_version):
            return False
        if not self.client.ready(min_version=min_version):
            return False
        if len(self.accounts) < expected_accounts:
            return False
        if len(self.securities) < expected_securities:
            return False
        # Only currently-present holdings (current >= 1) count toward expected.
        present_holdings = [h for h in self.holdings if h.current_version >= 1]
        if len(present_holdings) < expected_holdings:
            return False
        if not all(s.ready(min_version=min_version) for s in self.securities):
            return False
        if not all(a.day_scoped_ready(min_version=min_version) for a in self.accounts):
            return False
        return all(h.day_scoped_ready(min_version=min_version) for h in present_holdings)

    def summary(self) -> str:
        def _fmt(label: str, entity: EntityVersion) -> str:
            return f"{label}={entity.current_version}/{entity.closed_versions}"

        account_cur = min((e.current_version for e in self.accounts), default=0)
        account_closed = min((e.closed_versions for e in self.accounts), default=0)
        security_cur = min((e.current_version for e in self.securities), default=0)
        security_closed = min((e.closed_versions for e in self.securities), default=0)
        holding_cur = min((e.current_version for e in self.holdings), default=0)
        holding_closed = min((e.closed_versions for e in self.holdings), default=0)
        return (
            f"{_fmt('advisor', self.advisor)} {_fmt('client', self.client)} "
            f"account_min={account_cur}/{account_closed} "
            f"security_min={security_cur}/{security_closed} "
            f"holding_min={holding_cur}/{holding_closed} "
            f"(n_acc={len(self.accounts)} n_sec={len(self.securities)} "
            f"n_hld={len(self.holdings)})"
        )


def _entity_version_from_rows(
    rows: list[tuple[int, bool]],
) -> EntityVersion:
    """SCD2: (version_number, is_current) rows → EntityVersion."""
    current = 0
    closed = 0
    for version_number, is_current in rows:
        if is_current:
            current = max(current, version_number)
        else:
            closed += 1
    return EntityVersion(current, closed)


def _day_scoped_entity_version_from_rows(
    rows: list[tuple[date, int]],
    *,
    current_as_of: date | None = None,
) -> EntityVersion:
    """Day-scoped account/holding rows → EntityVersion.

    ``rows`` are ``(as_of_date, version_number)`` for one business key.
    When ``current_as_of`` is set (holdings), the position is current only if a
    row exists on that account-latest day; otherwise current_version=0 and all
    historical rows count as closed.
    """
    if not rows:
        return EntityVersion(0, 0)
    if current_as_of is None:
        latest_day = max(as_of for as_of, _ in rows)
    else:
        latest_day = current_as_of
    on_latest = [version for as_of, version in rows if as_of == latest_day]
    if not on_latest:
        return EntityVersion(0, len(rows))
    current = max(on_latest)
    return EntityVersion(current, len(rows) - 1)


async def fetch_portfolio_version_snapshot(
    database_url: str,
    *,
    advisor_id: str,
    client_id: str,
    account_ids: Sequence[str],
    cusips: Sequence[str],
) -> PortfolioVersionSnapshot:
    """Load current/closed version counts for advisor/client/account/security/holding."""
    account_ids_list = list(account_ids)
    cusips_list = list(cusips)

    def _query() -> PortfolioVersionSnapshot:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT version_number, ("out" = %s::timestamptz) AS is_current
                      FROM portfolio.advisor
                     WHERE advisor_id = %s
                    """,
                    (CURRENT_OUT, advisor_id),
                )
                advisor = _entity_version_from_rows(
                    [(int(r[0]), bool(r[1])) for r in cur.fetchall()]
                )

                cur.execute(
                    """
                    SELECT version_number, ("out" = %s::timestamptz) AS is_current
                      FROM portfolio.client
                     WHERE client_id = %s
                    """,
                    (CURRENT_OUT, client_id),
                )
                client = _entity_version_from_rows(
                    [(int(r[0]), bool(r[1])) for r in cur.fetchall()]
                )

                accounts: list[EntityVersion] = []
                for account_id in account_ids_list:
                    cur.execute(
                        """
                        SELECT as_of_date, version_number
                          FROM portfolio.account
                         WHERE account_id = %s
                        """,
                        (account_id,),
                    )
                    accounts.append(
                        _day_scoped_entity_version_from_rows(
                            [
                                (
                                    r[0]
                                    if isinstance(r[0], date)
                                    else date.fromisoformat(str(r[0])),
                                    int(r[1]),
                                )
                                for r in cur.fetchall()
                            ]
                        )
                    )

                securities: list[EntityVersion] = []
                for cusip in cusips_list:
                    cur.execute(
                        """
                        SELECT version_number, ("out" = %s::timestamptz) AS is_current
                          FROM portfolio.security
                         WHERE cusip = %s
                        """,
                        (CURRENT_OUT, cusip),
                    )
                    securities.append(
                        _entity_version_from_rows([(int(r[0]), bool(r[1])) for r in cur.fetchall()])
                    )

                holdings: list[EntityVersion] = []
                for account_id in account_ids_list:
                    cur.execute(
                        """
                        SELECT as_of_date
                          FROM portfolio.account
                         WHERE account_id = %s
                         ORDER BY as_of_date DESC, version_number DESC
                         LIMIT 1
                        """,
                        (account_id,),
                    )
                    account_day_row = cur.fetchone()
                    account_day: date | None = None
                    if account_day_row is not None:
                        raw = account_day_row[0]
                        account_day = raw if isinstance(raw, date) else date.fromisoformat(str(raw))
                    for cusip in cusips_list:
                        cur.execute(
                            """
                            SELECT h.as_of_date, h.version_number
                              FROM portfolio.holding h
                             WHERE h.account_id = %s
                               AND EXISTS (
                                     SELECT 1
                                       FROM portfolio.security s
                                      WHERE s.security_id = h.security_id
                                        AND s.cusip = %s
                                   )
                            """,
                            (account_id, cusip),
                        )
                        rows = [
                            (
                                r[0] if isinstance(r[0], date) else date.fromisoformat(str(r[0])),
                                int(r[1]),
                            )
                            for r in cur.fetchall()
                        ]
                        if rows:
                            holdings.append(
                                _day_scoped_entity_version_from_rows(
                                    rows, current_as_of=account_day
                                )
                            )

                return PortfolioVersionSnapshot(
                    advisor=advisor,
                    client=client,
                    accounts=tuple(accounts),
                    securities=tuple(securities),
                    holdings=tuple(holdings),
                )

    return await asyncio.to_thread(_query)


async def wait_for_portfolio_versions(
    database_url: str,
    *,
    advisor_id: str,
    client_id: str,
    account_ids: Sequence[str],
    cusips: Sequence[str],
    expected_holdings: int,
    min_version: int,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> PortfolioVersionSnapshot:
    """Poll until advisor/client/account/security/holding versions meet min_version."""
    expected_accounts = len(account_ids)
    expected_securities = len(set(cusips))
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: PortfolioVersionSnapshot | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_portfolio_version_snapshot(
            database_url,
            advisor_id=advisor_id,
            client_id=client_id,
            account_ids=account_ids,
            cusips=cusips,
        )
        if last.ready(
            min_version=min_version,
            expected_accounts=expected_accounts,
            expected_securities=expected_securities,
            expected_holdings=expected_holdings,
        ):
            if log is not None:
                await log(f"Entity versions ready: {last.summary()}")
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for entity versions (attempt {attempt}): "
                f"{last.summary()} want>={min_version}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        f"Timed out after {timeout_s:.0f}s waiting for entity versions "
        f"client_id={client_id} advisor_id={advisor_id} "
        f"version>={min_version}"
    )
    if last is not None:
        detail += f" (last: {last.summary()})"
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
                         FROM (
                           SELECT DISTINCT ON (account_id) account_id
                             FROM portfolio.account
                            WHERE account_id LIKE %s
                            ORDER BY account_id, as_of_date DESC, version_number DESC
                         ) latest_accounts),
                      (SELECT COUNT(*)::int
                         FROM (
                           SELECT DISTINCT ON (h.account_id, h.security_id)
                                  h.account_id, h.security_id
                             FROM portfolio.holding h
                             JOIN (
                               SELECT DISTINCT ON (account_id) account_id, as_of_date, "in"
                                 FROM portfolio.account
                                WHERE account_id LIKE %s
                                ORDER BY account_id, as_of_date DESC, version_number DESC
                             ) a
                               ON a.account_id = h.account_id
                              AND h.as_of_date = a.as_of_date
                              AND h."in" = a."in"
                            ORDER BY h.account_id, h.security_id, h.version_number DESC
                         ) latest_holdings),
                      (SELECT COUNT(DISTINCT s.security_id)::int
                         FROM portfolio.security s
                         JOIN (
                           SELECT DISTINCT ON (h.account_id, h.security_id)
                                  h.security_id
                             FROM portfolio.holding h
                             JOIN (
                               SELECT DISTINCT ON (account_id) account_id, as_of_date, "in"
                                 FROM portfolio.account
                                WHERE account_id LIKE %s
                                ORDER BY account_id, as_of_date DESC, version_number DESC
                             ) a
                               ON a.account_id = h.account_id
                              AND h.as_of_date = a.as_of_date
                              AND h."in" = a."in"
                            ORDER BY h.account_id, h.security_id, h.version_number DESC
                         ) lh
                           ON lh.security_id = s.security_id
                        WHERE s."out" = %s::timestamptz)
                    """,
                    (
                        f"{advisor_prefix}%",
                        CURRENT_OUT,
                        f"{client_prefix}%",
                        CURRENT_OUT,
                        f"{account_prefix}%",
                        f"{account_prefix}%",
                        f"{account_prefix}%",
                        CURRENT_OUT,
                    ),
                )
                row = cur.fetchone()
                if row is None:
                    return PortfolioSnapshot(0, 0, 0, 0, 0)
                return PortfolioSnapshot(*row)

    return await asyncio.to_thread(_query)


@dataclass(frozen=True)
class CurrentClient:
    client_id: str
    first_name: str
    last_name: str
    email: str
    version_number: int
    advisor_id: str


@dataclass(frozen=True)
class CurrentAccount:
    account_id: str
    status: str
    version_number: int
    as_of_date: str


async def fetch_current_account(
    database_url: str,
    *,
    account_id: str,
) -> CurrentAccount | None:
    """Latest account row (status, as_of, version), or None if no rows."""

    def _query() -> CurrentAccount | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT account_id, status::text, version_number, as_of_date
                      FROM portfolio.account
                     WHERE account_id = %s
                     ORDER BY as_of_date DESC, version_number DESC
                     LIMIT 1
                    """,
                    (account_id,),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                as_of = row[3]
                return CurrentAccount(
                    account_id=str(row[0]),
                    status=str(row[1]),
                    version_number=int(row[2]),
                    as_of_date=as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of),
                )

    return await asyncio.to_thread(_query)


async def fetch_account_version(
    database_url: str,
    *,
    account_id: str,
) -> EntityVersion:
    """Current/closed version counts for one account_id (day-scoped)."""

    def _query() -> EntityVersion:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT as_of_date, version_number
                      FROM portfolio.account
                     WHERE account_id = %s
                    """,
                    (account_id,),
                )
                rows = [
                    (
                        r[0] if isinstance(r[0], date) else date.fromisoformat(str(r[0])),
                        int(r[1]),
                    )
                    for r in cur.fetchall()
                ]
                return _day_scoped_entity_version_from_rows(rows)

    return await asyncio.to_thread(_query)


async def wait_for_current_account(
    database_url: str,
    *,
    account_id: str,
    status: str,
    min_version: int = 1,
    as_of_date: str | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> CurrentAccount:
    """Poll until the current account row matches status/version and optional as_of_date."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: CurrentAccount | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_current_account(database_url, account_id=account_id)
        as_of_ok = True
        if last is not None and as_of_date is not None and last.as_of_date != as_of_date:
            as_of_ok = False
        if (
            last is not None
            and last.status == status
            and last.version_number >= min_version
            and as_of_ok
        ):
            if log is not None:
                await log(
                    f"Account ready: account_id={account_id} "
                    f"status={last.status} version={last.version_number} "
                    f"as_of={last.as_of_date}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            detail = (
                "none"
                if last is None
                else (f"{last.status} v{last.version_number} as_of={last.as_of_date}")
            )
            await log(
                f"Waiting for account (attempt {attempt}): got={detail} "
                f"want={status} v>={min_version}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        "none"
        if last is None
        else (f"{last.status} v{last.version_number} as_of={last.as_of_date}")
    )
    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for account "
        f"account_id={account_id} got={detail} want={status} v>={min_version}"
    )


@dataclass(frozen=True)
class CurrentSecurityRow:
    security_id: int
    cusip: str
    ticker: str
    description: str
    version_number: int


async def fetch_current_security(
    database_url: str,
    *,
    cusip: str,
    ticker: str,
) -> CurrentSecurityRow | None:
    """Current security for (cusip, ticker) identity, or None."""

    def _query() -> CurrentSecurityRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT security_id, cusip, ticker, description, version_number
                      FROM portfolio.security
                     WHERE cusip = %s AND ticker = %s AND "out" = %s::timestamptz
                    """,
                    (cusip, ticker, CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return CurrentSecurityRow(
                    security_id=int(row[0]),
                    cusip=str(row[1]),
                    ticker=str(row[2]),
                    description=str(row[3]),
                    version_number=int(row[4]),
                )

    return await asyncio.to_thread(_query)


async def fetch_current_security_by_cusip(
    database_url: str,
    *,
    cusip: str,
) -> CurrentSecurityRow | None:
    """Legacy helper: any current security with this CUSIP (ambiguous if ticker differs)."""

    def _query() -> CurrentSecurityRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT security_id, cusip, ticker, description, version_number
                      FROM portfolio.security
                     WHERE cusip = %s AND "out" = %s::timestamptz
                     ORDER BY security_id
                     LIMIT 1
                    """,
                    (cusip, CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return CurrentSecurityRow(
                    security_id=int(row[0]),
                    cusip=str(row[1]),
                    ticker=str(row[2]),
                    description=str(row[3]),
                    version_number=int(row[4]),
                )

    return await asyncio.to_thread(_query)


async def fetch_security_version_by_cusip(
    database_url: str,
    *,
    cusip: str,
) -> EntityVersion:
    def _query() -> EntityVersion:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT version_number, ("out" = %s::timestamptz) AS is_current
                      FROM portfolio.security
                     WHERE cusip = %s
                    """,
                    (CURRENT_OUT, cusip),
                )
                rows = [(int(r[0]), bool(r[1])) for r in cur.fetchall()]
                return _entity_version_from_rows(rows)

    return await asyncio.to_thread(_query)


async def wait_for_current_security(
    database_url: str,
    *,
    cusip: str,
    ticker: str,
    description: str | None = None,
    min_version: int = 1,
    security_id: int | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> CurrentSecurityRow:
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: CurrentSecurityRow | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_current_security(database_url, cusip=cusip, ticker=ticker)
        if (
            last is not None
            and last.version_number >= min_version
            and (description is None or last.description == description)
            and (security_id is None or last.security_id == security_id)
        ):
            if log is not None:
                await log(
                    f"Security ready: cusip={cusip} security_id={last.security_id} "
                    f"ticker={last.ticker} version={last.version_number}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            detail = (
                "none"
                if last is None
                else (f"id={last.security_id} ticker={last.ticker} v{last.version_number}")
            )
            await log(
                f"Waiting for security (attempt {attempt}): "
                f"cusip={cusip} ticker={ticker} got={detail}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        "none"
        if last is None
        else (f"id={last.security_id} ticker={last.ticker} v{last.version_number}")
    )
    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for security "
        f"cusip={cusip} ticker={ticker} got={detail}"
    )


async def fetch_current_client(
    database_url: str,
    *,
    client_id: str,
) -> CurrentClient | None:
    """Current client profile row, or None if no open version."""

    def _query() -> CurrentClient | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT client_id, first_name, last_name, email, version_number, advisor_id
                      FROM portfolio.client
                     WHERE client_id = %s AND "out" = %s::timestamptz
                    """,
                    (client_id, CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return CurrentClient(
                    client_id=str(row[0]),
                    first_name=str(row[1]),
                    last_name=str(row[2]),
                    email=str(row[3]),
                    version_number=int(row[4]),
                    advisor_id=str(row[5]),
                )

    return await asyncio.to_thread(_query)


async def wait_for_current_client(
    database_url: str,
    *,
    client_id: str,
    first_name: str,
    last_name: str,
    email: str,
    min_version: int = 1,
    advisor_id: str | None = None,
    exact_version: int | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> CurrentClient:
    """Poll until the current client row matches name/email and min version."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: CurrentClient | None = None
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_current_client(database_url, client_id=client_id)
        version_ok = False
        if last is not None:
            if exact_version is not None:
                version_ok = last.version_number == exact_version
            else:
                version_ok = last.version_number >= min_version
        advisor_ok = advisor_id is None or (last is not None and last.advisor_id == advisor_id)
        if (
            last is not None
            and last.first_name == first_name
            and last.last_name == last_name
            and last.email == email
            and version_ok
            and advisor_ok
        ):
            if log is not None:
                await log(
                    f"Client profile ready: client_id={client_id} "
                    f"name={last.first_name} {last.last_name} email={last.email} "
                    f"advisor_id={last.advisor_id} version={last.version_number}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            detail = (
                "none"
                if last is None
                else (
                    f"{last.first_name} {last.last_name} <{last.email}> "
                    f"advisor={last.advisor_id} v{last.version_number}"
                )
            )
            want_v = f"v={exact_version}" if exact_version is not None else f"v>={min_version}"
            want_adv = "" if advisor_id is None else f" advisor={advisor_id}"
            await log(
                f"Waiting for client profile (attempt {attempt}): got={detail} "
                f"want={first_name} {last_name} <{email}>{want_adv} {want_v}"
            )
        await asyncio.sleep(poll_s)

    detail = (
        "none"
        if last is None
        else (
            f"{last.first_name} {last.last_name} <{last.email}> "
            f"advisor={last.advisor_id} v{last.version_number}"
        )
    )
    want_v = f"v={exact_version}" if exact_version is not None else f"v>={min_version}"
    want_adv = "" if advisor_id is None else f" advisor={advisor_id}"
    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for client profile "
        f"client_id={client_id} got={detail} "
        f"want={first_name} {last_name} <{email}>{want_adv} {want_v}"
    )


async def fetch_advisor_version(
    database_url: str,
    *,
    advisor_id: str,
) -> EntityVersion:
    """Current/closed version counts for one advisor_id."""

    def _query() -> EntityVersion:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT version_number, ("out" = %s::timestamptz) AS is_current
                      FROM portfolio.advisor
                     WHERE advisor_id = %s
                    """,
                    (CURRENT_OUT, advisor_id),
                )
                rows = [(int(r[0]), bool(r[1])) for r in cur.fetchall()]
                return _entity_version_from_rows(rows)

    return await asyncio.to_thread(_query)


async def wait_for_current_advisor(
    database_url: str,
    *,
    advisor_id: str,
    min_version: int = 1,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> EntityVersion:
    """Poll until the advisor has a current row at or above min_version."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last = EntityVersion(0, 0)
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_advisor_version(database_url, advisor_id=advisor_id)
        if last.ready(min_version=min_version):
            if log is not None:
                await log(
                    f"Advisor ready: advisor_id={advisor_id} "
                    f"current_v={last.current_version} closed={last.closed_versions}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for advisor (attempt {attempt}): advisor_id={advisor_id} "
                f"current_v={last.current_version} closed={last.closed_versions} "
                f"want_v>={min_version}"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for advisor "
        f"advisor_id={advisor_id} current_v={last.current_version} "
        f"closed={last.closed_versions} want_v>={min_version}"
    )


async def fetch_current_holding_cusips(
    database_url: str,
    *,
    account_id: str,
) -> set[str]:
    """CUSIPs of holdings from the account's latest load (same as_of_date + in)."""

    def _query() -> set[str]:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT s.cusip
                      FROM portfolio.holding h
                      JOIN portfolio.security s
                        ON s.security_id = h.security_id
                      JOIN (
                        SELECT as_of_date, "in"
                          FROM portfolio.account
                         WHERE account_id = %s
                         ORDER BY as_of_date DESC, version_number DESC
                         LIMIT 1
                      ) a ON h.as_of_date = a.as_of_date AND h."in" = a."in"
                     WHERE h.account_id = %s
                       AND s."out" = %s::timestamptz
                    """,
                    (account_id, account_id, CURRENT_OUT),
                )
                return {str(row[0]) for row in cur.fetchall()}

    return await asyncio.to_thread(_query)


async def fetch_holding_version(
    database_url: str,
    *,
    account_id: str,
    cusip: str,
) -> EntityVersion:
    """Current/closed version counts for one account+CUSIP holding (day-scoped).

    Current = present on the account's latest load (matching as_of_date + in).
    """

    def _query() -> EntityVersion:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT as_of_date, "in"
                      FROM portfolio.account
                     WHERE account_id = %s
                     ORDER BY as_of_date DESC, version_number DESC
                     LIMIT 1
                    """,
                    (account_id,),
                )
                account_tip = cur.fetchone()
                cur.execute(
                    """
                    SELECT h.as_of_date, h."in", h.version_number
                      FROM portfolio.holding h
                     WHERE h.account_id = %s
                       AND EXISTS (
                             SELECT 1
                               FROM portfolio.security s
                              WHERE s.security_id = h.security_id
                                AND s.cusip = %s
                           )
                    """,
                    (account_id, cusip),
                )
                rows = cur.fetchall()
                if not rows:
                    return EntityVersion(0, 0)
                if account_tip is None:
                    return EntityVersion(0, len(rows))
                tip_day, tip_in = account_tip[0], account_tip[1]
                on_tip = [
                    int(r[2])
                    for r in rows
                    if r[0] == tip_day and r[1] == tip_in
                ]
                if not on_tip:
                    return EntityVersion(0, len(rows))
                return EntityVersion(max(on_tip), len(rows) - 1)

    return await asyncio.to_thread(_query)


@dataclass(frozen=True)
class CurrentHoldingRow:
    account_id: str
    cusip: str
    quantity: float
    market_value: float
    version_number: int


async def fetch_current_holding(
    database_url: str,
    *,
    account_id: str,
    cusip: str,
) -> CurrentHoldingRow | None:
    """Latest holding for account+CUSIP on the account's latest day, or None if absent."""

    def _query() -> CurrentHoldingRow | None:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT h.account_id, s.cusip, h.quantity, h.market_value, h.version_number
                      FROM portfolio.holding h
                      JOIN portfolio.security s
                        ON s.security_id = h.security_id
                      JOIN (
                        SELECT as_of_date, "in"
                          FROM portfolio.account
                         WHERE account_id = %s
                         ORDER BY as_of_date DESC, version_number DESC
                         LIMIT 1
                      ) a ON h.as_of_date = a.as_of_date AND h."in" = a."in"
                     WHERE h.account_id = %s
                       AND s.cusip = %s
                       AND s."out" = %s::timestamptz
                     ORDER BY h.version_number DESC
                     LIMIT 1
                    """,
                    (account_id, account_id, cusip, CURRENT_OUT),
                )
                row = cur.fetchone()
                if row is None:
                    return None
                return CurrentHoldingRow(
                    account_id=str(row[0]),
                    cusip=str(row[1]),
                    quantity=_as_float(row[2]),
                    market_value=_as_float(row[3]),
                    version_number=int(row[4]),
                )

    return await asyncio.to_thread(_query)


async def fetch_duplicate_current_keys(
    database_url: str,
    *,
    client_id: str,
) -> list[str]:
    """Business keys with more than one current/latest row for this client (should be empty)."""

    def _query() -> list[str]:
        with psycopg.connect(database_url) as conn:
            with conn.cursor() as cur:
                dupes: list[str] = []
                cur.execute(
                    """
                    SELECT client_id, COUNT(*)
                      FROM portfolio.client
                     WHERE client_id = %s AND "out" = %s::timestamptz
                     GROUP BY client_id
                    HAVING COUNT(*) > 1
                    """,
                    (client_id, CURRENT_OUT),
                )
                for row in cur.fetchall():
                    dupes.append(f"client:{row[0]}={row[1]}")

                # More than one tip row for the same account_id (should be impossible).
                cur.execute(
                    """
                    SELECT a.account_id, COUNT(*)
                      FROM portfolio.account a
                     WHERE a.client_id = %s
                       AND (a.as_of_date, a.version_number) = (
                             SELECT a2.as_of_date, a2.version_number
                               FROM portfolio.account a2
                              WHERE a2.account_id = a.account_id
                              ORDER BY a2.as_of_date DESC, a2.version_number DESC
                              LIMIT 1
                           )
                     GROUP BY a.account_id
                    HAVING COUNT(*) > 1
                    """,
                    (client_id,),
                )
                for row in cur.fetchall():
                    dupes.append(f"account:{row[0]}={row[1]}")

                # Holdings on each account's latest load (matching as_of_date + in).
                cur.execute(
                    """
                    SELECT h.account_id, h.security_id, COUNT(*)
                      FROM portfolio.holding h
                      JOIN (
                        SELECT DISTINCT ON (account_id) account_id, as_of_date, "in"
                          FROM portfolio.account
                         WHERE client_id = %s
                         ORDER BY account_id, as_of_date DESC, version_number DESC
                      ) a
                        ON a.account_id = h.account_id
                       AND h.as_of_date = a.as_of_date
                       AND h."in" = a."in"
                     GROUP BY h.account_id, h.security_id
                    HAVING COUNT(*) > 1
                    """,
                    (client_id,),
                )
                for row in cur.fetchall():
                    dupes.append(f"holding:{row[0]}/{row[1]}={row[2]}")
                return dupes

    return await asyncio.to_thread(_query)


async def wait_for_account_holdings(
    database_url: str,
    *,
    account_id: str,
    expected_current_cusips: set[str],
    min_versions: dict[str, int] | None = None,
    timeout_s: float = 120.0,
    poll_s: float = 1.0,
    log: LogFn | None = None,
) -> set[str]:
    """Poll until current holding CUSIPs match expected (and optional min versions)."""
    wanted = set(expected_current_cusips)
    versions = min_versions or {}
    deadline = asyncio.get_running_loop().time() + timeout_s
    attempt = 0
    last: set[str] = set()
    while asyncio.get_running_loop().time() < deadline:
        attempt += 1
        last = await fetch_current_holding_cusips(database_url, account_id=account_id)
        versions_ok = True
        for cusip, min_version in versions.items():
            entity = await fetch_holding_version(database_url, account_id=account_id, cusip=cusip)
            if entity.current_version < min_version:
                versions_ok = False
                break
        if last == wanted and versions_ok:
            if log is not None:
                await log(
                    f"Account holdings ready: account_id={account_id} current_cusips={sorted(last)}"
                )
            return last
        if log is not None and (attempt == 1 or attempt % 5 == 0):
            await log(
                f"Waiting for account holdings (attempt {attempt}): "
                f"got={sorted(last)} want={sorted(wanted)}"
            )
        await asyncio.sleep(poll_s)

    raise AssertionError(
        f"Timed out after {timeout_s:.0f}s waiting for holdings "
        f"account_id={account_id} got={sorted(last)} want={sorted(wanted)}"
    )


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
