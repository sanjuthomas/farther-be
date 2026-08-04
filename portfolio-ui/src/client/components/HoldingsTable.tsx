import type { HoldingRow, PortfolioResponse } from "../../shared/types";

type Props = {
  portfolio: PortfolioResponse;
};

type AccountGroup = {
  accountId: string;
  accountType: string;
  custodian: string;
  accountStatus: string;
  cashBalance: string;
  accountTotalValue: string;
  holdings: HoldingRow[];
};

function money(value: string): string {
  const n = Number(value);
  if (Number.isNaN(n)) return value;
  return n.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

/** Share quantity: at most two fractional digits (e.g. 12.99). */
function quantity(value: string): string {
  const n = Number(value);
  if (Number.isNaN(n)) return value;
  return n.toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
}

export function groupHoldingsByAccount(holdings: HoldingRow[]): AccountGroup[] {
  const byAccount = new Map<string, AccountGroup>();
  for (const row of holdings) {
    let group = byAccount.get(row.accountId);
    if (!group) {
      group = {
        accountId: row.accountId,
        accountType: row.accountType,
        custodian: row.custodian,
        accountStatus: row.accountStatus,
        cashBalance: row.cashBalance,
        accountTotalValue: row.accountTotalValue,
        holdings: [],
      };
      byAccount.set(row.accountId, group);
    }
    group.holdings.push(row);
  }
  return [...byAccount.values()].sort((a, b) => a.accountId.localeCompare(b.accountId));
}

export function HoldingsTable({ portfolio }: Props) {
  if (portfolio.holdings.length === 0) {
    return (
      <div className="empty">
        No holdings for {portfolio.clientId} on {portfolio.asOfDate}.
      </div>
    );
  }

  const accounts = groupHoldingsByAccount(portfolio.holdings);

  return (
    <div className="account-panes">
      {accounts.map((account) => (
        <section key={account.accountId} className="account-pane">
          <header className="account-pane-header">
            <div>
              <h2>{account.accountId}</h2>
              <p className="panel-sub">
                {account.accountType} · {account.custodian} · {account.accountStatus}
              </p>
            </div>
            <div className="account-stats">
              <div className="stat">
                <span className="label">Cash</span>
                <span className="value">{money(account.cashBalance)}</span>
              </div>
              <div className="stat">
                <span className="label">Account total</span>
                <span className="value">{money(account.accountTotalValue)}</span>
              </div>
              <div className="stat">
                <span className="label">Positions</span>
                <span className="value">{account.holdings.length}</span>
              </div>
            </div>
          </header>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Ticker</th>
                  <th>Description</th>
                  <th>CUSIP</th>
                  <th>Qty</th>
                  <th>Price</th>
                  <th>Market value</th>
                  <th>Cost basis</th>
                  <th>Asset class</th>
                </tr>
              </thead>
              <tbody>
                {account.holdings.map((row) => (
                  <tr key={`${row.securityId}-${row.holdingVersion}`}>
                    <td>{row.ticker}</td>
                    <td className="desc">{row.securityDescription}</td>
                    <td>{row.cusip}</td>
                    <td>{quantity(row.quantity)}</td>
                    <td>{money(row.price)}</td>
                    <td>{money(row.marketValue)}</td>
                    <td>{money(row.costBasis)}</td>
                    <td>{row.assetClass}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}
