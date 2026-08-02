import { describe, expect, it } from "vitest";
import {
  ageSeconds,
  computeOffsetPublishLag,
  computePartitionLag,
  computePublishLag,
  sumTopicMessages,
} from "../../src/server/metrics/lag";

describe("computeOffsetPublishLag", () => {
  it("is zero when table is empty", () => {
    expect(computeOffsetPublishLag(0, null)).toBe(0);
    expect(computeOffsetPublishLag(0, 0)).toBe(0);
  });

  it("treats missing JDBC offset as full backlog", () => {
    expect(computeOffsetPublishLag(12, null)).toBe(12);
  });

  it("subtracts incrementing offset from max id", () => {
    expect(computeOffsetPublishLag(24, 20)).toBe(4);
    expect(computeOffsetPublishLag(20, 20)).toBe(0);
    expect(computeOffsetPublishLag(19, 20)).toBe(0);
  });
});

describe("computePublishLag", () => {
  it("uses offset lag when topic has not caught up", () => {
    expect(computePublishLag(24, 20, 24, 20)).toBe(4);
  });

  it("does not stay elevated when JDBC offset lags behind already-published messages", () => {
    // Stress burst already on the topic; Connect offset store still 3000 behind.
    expect(computePublishLag(9140, 6140, 9137, 9137)).toBe(0);
  });

  it("reports backlog when both offset and topic are behind", () => {
    expect(computePublishLag(100, 90, 100, 95)).toBe(5);
  });
});

describe("computePartitionLag", () => {
  it("uses end offset when nothing committed", () => {
    expect(computePartitionLag(10n, null)).toBe(10);
  });

  it("does not go negative", () => {
    expect(computePartitionLag(5n, 8n)).toBe(0);
  });

  it("reports positive lag", () => {
    expect(computePartitionLag(40n, 37n)).toBe(3);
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

describe("sumTopicMessages", () => {
  it("sums partition end offsets", () => {
    expect(
      sumTopicMessages([
        { endOffset: "11" },
        { endOffset: "3" },
        { endOffset: "2" },
        { endOffset: "8" },
      ]),
    ).toBe(24);
  });
});
