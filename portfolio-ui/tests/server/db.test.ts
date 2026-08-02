import { describe, expect, it, vi } from "vitest";

vi.mock("pg", () => {
  const query = vi.fn(async () => ({ rows: [{ ok: true }] }));
  const end = vi.fn(async () => undefined);
  return {
    default: {
      Pool: vi.fn(function Pool() {
        return { query, end };
      }),
    },
  };
});

import { createPortfolioDb } from "../../src/server/db";
import { testConfig } from "../helpers";

describe("createPortfolioDb", () => {
  it("queries through the pool", async () => {
    const db = createPortfolioDb(testConfig());
    const result = await db.query("select 1");
    expect(result.rows[0]).toEqual({ ok: true });
    await db.end();
  });
});
