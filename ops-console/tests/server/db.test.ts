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

import { createDb, createPortfolioDb } from "../../src/server/db";
import { testConfig } from "../helpers";

describe("createDb", () => {
  it("builds ops and portfolio pools from config", () => {
    const ops = createDb(testConfig({ databaseUrl: "postgresql://a/ops" })) as unknown as {
      connectionString: string;
      max: number;
    };
    const portfolio = createPortfolioDb(
      testConfig({ portfolioDatabaseUrl: "postgresql://a/farther" }),
    ) as unknown as {
      connectionString: string;
      max: number;
    };
    expect(ops.connectionString).toBe("postgresql://a/ops");
    expect(ops.max).toBe(5);
    expect(portfolio.connectionString).toBe("postgresql://a/farther");
  });
});
