import pg from "pg";
import type { AppConfig } from "./config.js";

export type Db = pg.Pool;

export function createDb(config: AppConfig): Db {
  return new pg.Pool({
    connectionString: config.databaseUrl,
    max: 5,
  });
}
