import { describe, expect, it } from "vitest";
import { ageSeconds, computeOutboxLag } from "../../src/server/metrics/lag";

describe("computeOutboxLag", () => {
  it("is zero when outbox is empty", () => {
    expect(computeOutboxLag(0)).toBe(0);
  });

  it("reports unprocessed count", () => {
    expect(computeOutboxLag(4)).toBe(4);
    expect(computeOutboxLag(-1)).toBe(0);
  });
});

describe("ageSeconds", () => {
  it("returns null for missing timestamps", () => {
    expect(ageSeconds(null, new Date())).toBeNull();
  });

  it("floors elapsed seconds", () => {
    const now = new Date("2026-08-02T12:00:10.900Z");
    const from = new Date("2026-08-02T12:00:00.000Z");
    expect(ageSeconds(from, now)).toBe(10);
  });
});
