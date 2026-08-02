import pg from "pg";
import type { AppConfig } from "./config.js";

export type PortfolioDb = {
  query: <T extends pg.QueryResultRow = pg.QueryResultRow>(
    text: string,
    params?: unknown[],
  ) => Promise<pg.QueryResult<T>>;
  end: () => Promise<void>;
};

export function createPortfolioDb(config: AppConfig): PortfolioDb {
  const pool = new pg.Pool({ connectionString: config.portfolioDatabaseUrl });
  return {
    query: (text, params) => pool.query(text, params),
    end: () => pool.end(),
  };
}
