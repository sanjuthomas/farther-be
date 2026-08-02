import pg from "pg";
import type { AppConfig } from "./config.js";

export type Db = pg.Pool;

export function createPool(connectionString: string, max = 5): Db {
  return new pg.Pool({
    connectionString,
    max,
  });
}

export function createDb(config: AppConfig): Db {
  return createPool(config.databaseUrl);
}

export function createPortfolioDb(config: AppConfig): Db {
  return createPool(config.portfolioDatabaseUrl);
}
