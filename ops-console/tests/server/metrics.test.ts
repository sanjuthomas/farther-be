import { describe, expect, it, vi } from "vitest";
import { fetchArrivalSnapshot } from "../../src/server/metrics/arrival";
import { fetchOutboxSnapshot } from "../../src/server/metrics/outbox";
import { fetchOverview } from "../../src/server/metrics/overview";
import { fetchStagingSnapshot } from "../../src/server/metrics/staging";
import type { Db } from "../../src/server/db";

function dbFromSql(handler: (sql: string) => { rows: unknown[] }): Db {
  return {
    query: vi.fn(async (sql: string) => handler(sql)),
  } as unknown as Db;
}

describe("fetchArrivalSnapshot", () => {
  it("aggregates statuses and ages", async () => {
    const now = new Date("2026-08-02T12:00:10.000Z");
    const db = dbFromSql((sql) => {
      if (sql.includes("GROUP BY status")) {
        return {
          rows: [
            { status: "ACCEPTED", count: "2" },
            { status: "PROCESSED", count: "5" },
          ],
        };
      }
      if (sql.includes("INTERVAL '1 hour'")) {
        return { rows: [{ last1h: "1", last24h: "7" }] };
      }
      if (sql.includes("status = 'ACCEPTED'")) {
        return { rows: [{ recorded_at: new Date("2026-08-02T12:00:00.000Z"), claimed_at: null }] };
      }
      if (sql.includes("status = 'PROCESSING'")) {
        return { rows: [] };
      }
      if (sql.includes("status = 'FAILED'")) {
        return { rows: [] };
      }
      return {
        rows: [
          {
            id: "9",
            event_id: "e9",
            status: "ACCEPTED",
            source: "harness",
            absolute_path: "/a.zip",
            owner: null,
            claimed_at: null,
            recorded_at: new Date("2026-08-02T11:59:00.000Z"),
            attempt_count: 0,
            last_error: null,
          },
        ],
      };
    });

    const snap = await fetchArrivalSnapshot(db, now);
    expect(snap.byStatus.ACCEPTED).toBe(2);
    expect(snap.byStatus.PROCESSED).toBe(5);
    expect(snap.byStatus.FAILED).toBe(0);
    expect(snap.total).toBe(7);
    expect(snap.last1h).toBe(1);
    expect(snap.oldestAcceptedAgeSeconds).toBe(10);
    expect(snap.oldestProcessingAgeSeconds).toBeNull();
    expect(snap.recent[0]?.eventId).toBe("e9");
    expect(snap.failed).toEqual([]);
  });

  it("uses claimed_at for oldest processing age", async () => {
    const now = new Date("2026-08-02T12:01:00.000Z");
    const db = dbFromSql((sql) => {
      if (sql.includes("GROUP BY status")) {
        return { rows: [{ status: "PROCESSING", count: "1" }] };
      }
      if (sql.includes("INTERVAL '1 hour'")) {
        return { rows: [{ last1h: "0", last24h: "1" }] };
      }
      if (sql.includes("status = 'ACCEPTED'")) {
        return { rows: [] };
      }
      if (sql.includes("status = 'PROCESSING'")) {
        return {
          rows: [
            {
              claimed_at: new Date("2026-08-02T12:00:00.000Z"),
              recorded_at: new Date("2026-08-02T11:00:00.000Z"),
            },
          ],
        };
      }
      if (sql.includes("status = 'FAILED'")) {
        return {
          rows: [
            {
              id: "2",
              event_id: "e2",
              absolute_path: "/bad.zip",
              attempt_count: 3,
              last_error: "Zip file not found",
              failed_at: new Date("2026-08-02T12:00:30.000Z"),
              recorded_at: new Date("2026-08-02T11:50:00.000Z"),
            },
          ],
        };
      }
      return {
        rows: [
          {
            id: "1",
            event_id: "e1",
            status: "PROCESSING",
            source: "harness",
            absolute_path: "/b.zip",
            owner: "stager-1",
            claimed_at: new Date("2026-08-02T12:00:00.000Z"),
            recorded_at: new Date("2026-08-02T11:00:00.000Z"),
            attempt_count: 0,
            last_error: null,
          },
        ],
      };
    });
    const snap = await fetchArrivalSnapshot(db, now);
    expect(snap.oldestProcessingAgeSeconds).toBe(60);
    expect(snap.recent[0]?.claimedAt).toContain("2026-08-02");
    expect(snap.failed).toHaveLength(1);
    expect(snap.failed[0]?.lastError).toBe("Zip file not found");
  });
});

describe("fetchStagingSnapshot", () => {
  it("maps feed_file totals", async () => {
    const db = dbFromSql((sql) => {
      if (sql.includes("FROM ops.feed_file") && sql.includes("COUNT(*)")) {
        return {
          rows: [{ total: "10", last1h: "2", last24h: "8", zips: "3" }],
        };
      }
      if (sql.includes("PROCESSING")) {
        return { rows: [{ count: "1" }] };
      }
      return {
        rows: [
          {
            id: "3",
            event_id: "e",
            zip_file_name: "z.zip",
            file_name: "CLT-1.json",
            client_id: "CLT-1",
            absolute_path: "/s/z.zip/CLT-1.json",
            recorded_at: new Date("2026-08-02T10:00:00.000Z"),
          },
        ],
      };
    });
    const snap = await fetchStagingSnapshot(db);
    expect(snap.feedFileTotal).toBe(10);
    expect(snap.distinctZips).toBe(3);
    expect(snap.processingClaims).toBe(1);
    expect(snap.recent[0]?.clientId).toBe("CLT-1");
  });
});

describe("fetchOutboxSnapshot / overview", () => {
  it("computes outbox lag from unprocessed rows", async () => {
    const db = dbFromSql((sql) => {
      if (sql.includes("unprocessed") || (sql.includes("MAX(id)") && sql.includes("COUNT(*)"))) {
        return { rows: [{ max_id: "20", total: "20", unprocessed: "2", claimed: "1" }] };
      }
      if (sql.includes("MAX(id)")) {
        return { rows: [{ max_id: "20" }] };
      }
      if (sql.includes("GROUP BY status")) {
        return { rows: [] };
      }
      if (sql.includes("INTERVAL '1 hour'") && sql.includes("webhook_event")) {
        return { rows: [{ last1h: "0", last24h: "0" }] };
      }
      if (sql.includes("status = 'ACCEPTED'") || sql.includes("status = 'PROCESSING'")) {
        return { rows: [] };
      }
      if (sql.includes("FROM ops.webhook_event")) {
        return { rows: [] };
      }
      if (sql.includes("FROM ops.feed_file") && sql.includes("COUNT(*)")) {
        return {
          rows: [{ total: "20", last1h: "0", last24h: "20", zips: "2" }],
        };
      }
      if (sql.includes("PROCESSING")) {
        return { rows: [{ count: "0" }] };
      }
      return { rows: [] };
    });

    const snap = await fetchOutboxSnapshot(db);
    expect(snap.outboxLag).toBe(2);
    expect(snap.unprocessedCount).toBe(2);
    expect(snap.claimedCount).toBe(1);
    expect(snap.feedFileTotal).toBe(20);
    expect(snap.maxFeedFileId).toBe(20);
    expect(snap.duplicatePayloadLast24h).toBe(0);
    expect(snap.recentDuplicatePayload).toEqual([]);

    const portfolioDb = {
      query: vi.fn(async (sql: string) => {
        if (sql.includes("AS advisors")) {
          return {
            rows: [
              {
                advisors: "1",
                clients: "2",
                accounts: "3",
                holdings: "4",
                securities: "5",
                clients_1h: "0",
                clients_24h: "2",
              },
            ],
          };
        }
        return { rows: [] };
      }),
    };

    const overview = await fetchOverview(db, portfolioDb as never);
    expect(overview.outbox.outboxLag).toBe(2);
    expect(overview.portfolio.currentClients).toBe(2);
    expect(overview.generatedAt).toMatch(/T/);
  });

  it("defaults empty feed_file aggregates to zero", async () => {
    const db = dbFromSql((sql) => {
      if (sql.includes("ORDER BY")) {
        return { rows: [] };
      }
      if (sql.includes("terminal_outcome = 'duplicate_payload'")) {
        return { rows: [{ count: "0" }] };
      }
      return { rows: [{}] };
    });
    const snap = await fetchOutboxSnapshot(db);
    expect(snap).toEqual({
      maxFeedFileId: 0,
      feedFileTotal: 0,
      unprocessedCount: 0,
      claimedCount: 0,
      outboxLag: 0,
      duplicatePayloadLast24h: 0,
      recentDuplicatePayload: [],
    });
  });

  it("includes checksum skip counts and recent rows", async () => {
    const processedAt = new Date("2026-08-04T14:00:00.000Z");
    const db = dbFromSql((sql) => {
      if (sql.includes("MAX(id)") && sql.includes("unprocessed")) {
        return { rows: [{ max_id: "5", total: "5", unprocessed: "0", claimed: "0" }] };
      }
      if (sql.includes("terminal_outcome = 'duplicate_payload'") && sql.includes("COUNT(*)")) {
        return { rows: [{ count: "2" }] };
      }
      if (sql.includes("terminal_outcome = 'duplicate_payload'") && sql.includes("ORDER BY")) {
        return {
          rows: [
            {
              id: "5",
              client_id: "CLT-1",
              file_name: "CLT-1.json",
              payload_checksum: "abcdef0123456789",
              processed_at: processedAt,
            },
          ],
        };
      }
      return { rows: [] };
    });

    const snap = await fetchOutboxSnapshot(db);
    expect(snap.duplicatePayloadLast24h).toBe(2);
    expect(snap.recentDuplicatePayload).toEqual([
      {
        id: 5,
        clientId: "CLT-1",
        fileName: "CLT-1.json",
        payloadChecksum: "abcdef0123456789",
        processedAt: "2026-08-04T14:00:00.000Z",
      },
    ]);
  });
});
