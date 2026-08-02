import type { ClientOption, HoldingRow, PortfolioResponse } from "../shared/types.js";
import type { PortfolioDb } from "./db.js";

function asDateString(value: unknown): string {
  if (value instanceof Date) {
    return value.toISOString().slice(0, 10);
  }
  return String(value).slice(0, 10);
}

function asIso(value: unknown): string {
  if (value instanceof Date) {
    return value.toISOString();
  }
  return String(value);
}

function mapHolding(row: Record<string, unknown>): HoldingRow {
  return {
    clientId: String(row.client_id),
    firstName: String(row.first_name),
    lastName: String(row.last_name),
    email: String(row.email),
    advisorId: String(row.advisor_id),
    asOfDate: asDateString(row.as_of_date),
    accountId: String(row.account_id),
    accountType: String(row.account_type),
    custodian: String(row.custodian),
    accountStatus: String(row.account_status),
    cashBalance: String(row.cash_balance),
    accountTotalValue: String(row.account_total_value),
    accountVersion: Number(row.account_version),
    securityId: Number(row.security_id),
    quantity: String(row.quantity),
    price: String(row.price),
    marketValue: String(row.market_value),
    costBasis: String(row.cost_basis),
    holdingVersion: Number(row.holding_version),
    eventTimestamp: asIso(row.event_timestamp),
    ticker: String(row.ticker),
    cusip: String(row.cusip),
    securityDescription: String(row.security_description),
    assetClass: String(row.asset_class),
  };
}

export async function listClients(db: PortfolioDb): Promise<ClientOption[]> {
  const result = await db.query<{
    client_id: string;
    first_name: string;
    last_name: string;
    email: string;
  }>(
    `
    SELECT DISTINCT ON (client_id)
           client_id, first_name, last_name, email
      FROM portfolio.client
     ORDER BY client_id, version_number DESC
    `,
  );
  return result.rows.map((row) => ({
    clientId: row.client_id,
    firstName: row.first_name,
    lastName: row.last_name,
    email: row.email,
  }));
}

export async function listAsOfDates(
  db: PortfolioDb,
  clientId: string,
): Promise<string[]> {
  const result = await db.query<{ as_of_date: Date | string }>(
    `
    SELECT DISTINCT as_of_date
      FROM portfolio.account
     WHERE client_id = $1
     ORDER BY as_of_date DESC
    `,
    [clientId],
  );
  return result.rows.map((row) => asDateString(row.as_of_date));
}

export async function loadPortfolio(
  db: PortfolioDb,
  clientId: string,
  asOfDate: string,
): Promise<PortfolioResponse> {
  const result = await db.query<Record<string, unknown>>(
    `
    SELECT *
      FROM portfolio.v_client_holding
     WHERE client_id = $1
       AND as_of_date = $2::date
     ORDER BY account_id, cusip
    `,
    [clientId, asOfDate],
  );
  return {
    clientId,
    asOfDate,
    holdings: result.rows.map(mapHolding),
  };
}
