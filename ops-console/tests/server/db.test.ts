import { describe, expect, it, vi } from "vitest";

vi.mock("pg", () => {
  class Pool {
    connectionString: string;
    max: number;
    constructor(opts: { connectionString: string; max: number }) {
      this.connectionString = opts.connectionString;
      this.max = opts.max;
    }
  }
  return { default: { Pool } };
});

import { createDb } from "../../src/server/db";
import { testConfig } from "../helpers";

describe("createDb", () => {
  it("builds a pool from config", () => {
    const pool = createDb(testConfig({ databaseUrl: "postgresql://a/b" })) as unknown as {
      connectionString: string;
      max: number;
    };
    expect(pool.connectionString).toBe("postgresql://a/b");
    expect(pool.max).toBe(5);
  });
});
