import type { PortfolioClientRow, PortfolioSnapshot } from "../../shared/types.js";
import type { Db } from "../db.js";

const CURRENT_OUT = "9999-12-31 23:59:59+00";

type ClientRow = {
  client_id: string;
  advisor_id: string;
  version_number: number;
  first_name: string;
  last_name: string;
  event_timestamp: Date;
  in_at: Date;
};

export async function fetchPortfolioSnapshot(db: Db): Promise<PortfolioSnapshot> {
  const [countsRes, recentRes] = await Promise.all([
    db.query<{
      advisors: string;
      clients: string;
      accounts: string;
      holdings: string;
      securities: string;
      clients_1h: string;
      clients_24h: string;
    }>(
      `SELECT
         (SELECT COUNT(*)::text FROM portfolio.advisor WHERE "out" = $1::timestamptz) AS advisors,
         (SELECT COUNT(*)::text FROM portfolio.client WHERE "out" = $1::timestamptz) AS clients,
         (SELECT COUNT(*)::text FROM (
            SELECT DISTINCT ON (account_id) account_id
              FROM portfolio.account
             ORDER BY account_id, as_of_date DESC, version_number DESC
         ) latest_accounts) AS accounts,
         (SELECT COUNT(*)::text FROM (
            SELECT DISTINCT ON (h.account_id, h.security_id) h.account_id
              FROM portfolio.holding h
              JOIN (
                SELECT DISTINCT ON (account_id) account_id, as_of_date
                  FROM portfolio.account
                 ORDER BY account_id, as_of_date DESC, version_number DESC
              ) cur ON cur.account_id = h.account_id AND cur.as_of_date = h.as_of_date
             ORDER BY h.account_id, h.security_id, h.version_number DESC
         ) latest_holdings) AS holdings,
         (SELECT COUNT(*)::text FROM portfolio.security WHERE "out" = $1::timestamptz) AS securities,
         (SELECT COUNT(*)::text
            FROM portfolio.client
           WHERE "out" = $1::timestamptz
             AND "in" >= NOW() - INTERVAL '1 hour') AS clients_1h,
         (SELECT COUNT(*)::text
            FROM portfolio.client
           WHERE "out" = $1::timestamptz
             AND "in" >= NOW() - INTERVAL '24 hours') AS clients_24h`,
      [CURRENT_OUT],
    ),
    db.query<ClientRow>(
      `SELECT client_id, advisor_id, version_number, first_name, last_name,
              event_timestamp, "in" AS in_at
         FROM portfolio.client
        WHERE "out" = $1::timestamptz
        ORDER BY "in" DESC
        LIMIT 20`,
      [CURRENT_OUT],
    ),
  ]);

  const counts = countsRes.rows[0];
  const recent: PortfolioClientRow[] = recentRes.rows.map((row) => ({
    clientId: row.client_id,
    advisorId: row.advisor_id,
    versionNumber: Number(row.version_number),
    firstName: row.first_name,
    lastName: row.last_name,
    eventTimestamp: row.event_timestamp.toISOString(),
    inAt: row.in_at.toISOString(),
  }));

  return {
    currentAdvisors: Number(counts?.advisors ?? 0),
    currentClients: Number(counts?.clients ?? 0),
    currentAccounts: Number(counts?.accounts ?? 0),
    currentHoldings: Number(counts?.holdings ?? 0),
    currentSecurities: Number(counts?.securities ?? 0),
    clientsLast1h: Number(counts?.clients_1h ?? 0),
    clientsLast24h: Number(counts?.clients_24h ?? 0),
    recent,
  };
}
