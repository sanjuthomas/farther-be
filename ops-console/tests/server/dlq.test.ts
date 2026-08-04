import { describe, expect, it, vi } from "vitest";
import {
  DlqConflictError,
  DlqNotFoundError,
  DLQ_CURRENT_OUT,
  fetchDlqList,
  fetchLiveDlqEntry,
  portfolioClientLoadedSince,
  saveRepairedDlqPayload,
} from "../../src/server/metrics/dlq";

const CURRENT = DLQ_CURRENT_OUT;

function sampleLiveRow(overrides: Record<string, unknown> = {}) {
  return {
    id: 10,
    dlq_id: 7,
    version_number: 1,
    status: "NEW",
    recorded_at: new Date("2026-08-03T12:00:00.000Z"),
    client_id: "CLT-1",
    event_id: "evt-1",
    webhook_event_id: 3,
    zip_file_name: "a.zip",
    file_name: "CLT-1.json",
    absolute_path: "/farther-feed/staging/a.zip/CLT-1.json",
    payload: '{"client_id":"CLT-1"}',
    error_code: "MALFORMED_JSON",
    detail: "Unexpected end-of-input",
    attempt_count: 1,
    resubmit_event_id: null,
    related_dlq_id: null,
    mutated_by: null,
    in: new Date("2026-08-03T12:00:00.000Z"),
    out: CURRENT,
    ...overrides,
  };
}

describe("dlq metrics", () => {
  it("lists live DLQ entries with counts", async () => {
    const query = vi.fn(async (sql: string) => {
      if (sql.includes("COUNT(*) FILTER")) {
        return { rows: [{ total: "2", last1h: "1", last24h: "2" }] };
      }
      if (sql.includes("GROUP BY status")) {
        return {
          rows: [
            { status: "NEW", count: "1" },
            { status: "REPAIRED", count: "1" },
          ],
        };
      }
      if (sql.includes("GROUP BY error_code")) {
        return {
          rows: [
            { error_code: "MALFORMED_JSON", count: "1" },
            { error_code: "TOTAL_VALUE", count: "1" },
          ],
        };
      }
      if (sql.includes("CASE status")) {
        return {
          rows: [
            sampleLiveRow(),
            sampleLiveRow({
              id: 11,
              dlq_id: 8,
              client_id: "CLT-2",
              status: "REPAIRED",
              version_number: 2,
            }),
          ],
        };
      }
      return { rows: [] };
    });

    const snap = await fetchDlqList({ query } as never);
    expect(snap.total).toBe(2);
    expect(snap.byStatus.NEW).toBe(1);
    expect(snap.byStatus.REPAIRED).toBe(1);
    expect(snap.byErrorCode.MALFORMED_JSON).toBe(1);
    expect(snap.entries).toHaveLength(2);
    expect(snap.entries[0]).toMatchObject({
      dlqId: 7,
      versionNumber: 1,
      status: "NEW",
      errorCode: "MALFORMED_JSON",
      clientId: "CLT-1",
    });
    expect(snap.entries[1].status).toBe("REPAIRED");
    expect(query.mock.calls[0][1][0]).toEqual(CURRENT);
  });

  it("returns null when live entry missing", async () => {
    const query = vi.fn(async () => ({ rows: [] }));
    expect(await fetchLiveDlqEntry({ query } as never, 99)).toBeNull();
  });

  it("saves a repaired payload as the next version", async () => {
    const live = sampleLiveRow();
    const next = sampleLiveRow({
      id: 12,
      version_number: 2,
      status: "REPAIRED",
      payload: '{\n  "client_id": "CLT-1",\n  "fixed": true\n}\n',
      mutated_by: "ops-admin",
      in: new Date("2026-08-03T13:00:00.000Z"),
    });
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql === "BEGIN" || sql === "COMMIT" || sql === "ROLLBACK") {
          return { rows: [] };
        }
        if (sql.includes("FOR UPDATE")) {
          return { rows: [live] };
        }
        if (sql.includes("SELECT NOW()")) {
          return { rows: [{ now: new Date("2026-08-03T13:00:00.000Z") }] };
        }
        if (sql.trimStart().startsWith("UPDATE")) {
          return { rowCount: 1, rows: [] };
        }
        if (sql.trimStart().startsWith("INSERT")) {
          expect(sql).toContain("::ops.feed_dlq_status");
          const params = client.query.mock.calls.find((c) =>
            String(c[0]).trimStart().startsWith("INSERT"),
          )?.[1] as unknown[];
          expect(params[2]).toBe("REPAIRED");
          return { rows: [next] };
        }
        return { rows: [] };
      }),
      release: vi.fn(),
    };
    const db = {
      connect: vi.fn(async () => client),
      query: vi.fn(),
    };

    const entry = await saveRepairedDlqPayload(
      db as never,
      7,
      '{\n  "client_id": "CLT-1",\n  "fixed": true\n}\n',
      "ops-admin",
    );
    expect(entry.versionNumber).toBe(2);
    expect(entry.status).toBe("REPAIRED");
    expect(entry.payload).toContain("fixed");
    expect(entry.mutatedBy).toBe("ops-admin");
    expect(client.release).toHaveBeenCalled();
  });

  it("throws not found when repairing a missing live row", async () => {
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql === "BEGIN" || sql === "ROLLBACK") return { rows: [] };
        if (sql.includes("FOR UPDATE")) return { rows: [] };
        return { rows: [] };
      }),
      release: vi.fn(),
    };
    const db = { connect: vi.fn(async () => client), query: vi.fn() };
    await expect(saveRepairedDlqPayload(db as never, 7, "{}", "ops-admin")).rejects.toBeInstanceOf(
      DlqNotFoundError,
    );
  });

  it("throws conflict when close updates zero rows", async () => {
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql === "BEGIN" || sql === "ROLLBACK") return { rows: [] };
        if (sql.includes("FOR UPDATE")) return { rows: [sampleLiveRow()] };
        if (sql.includes("SELECT NOW()")) {
          return { rows: [{ now: new Date("2026-08-03T13:00:00.000Z") }] };
        }
        if (sql.trimStart().startsWith("UPDATE")) return { rowCount: 0, rows: [] };
        return { rows: [] };
      }),
      release: vi.fn(),
    };
    const db = { connect: vi.fn(async () => client), query: vi.fn() };
    await expect(saveRepairedDlqPayload(db as never, 7, "{}", "ops-admin")).rejects.toBeInstanceOf(
      DlqConflictError,
    );
  });

  it("detects portfolio load via account.in (day-scoped, no out)", async () => {
    const since = new Date("2026-08-03T21:27:31.000Z");
    const query = vi.fn(async (sql: string, params: unknown[]) => {
      expect(sql).toContain("portfolio.account");
      expect(sql).toContain('"in" >= $2');
      expect(sql).not.toContain('"out"');
      expect(params).toEqual(["CLT-1", since]);
      return { rows: [{ ok: true }] };
    });
    await expect(
      portfolioClientLoadedSince({ query } as never, "CLT-1", since),
    ).resolves.toBe(true);
  });
});
