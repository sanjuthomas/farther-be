import { describe, expect, it, vi } from "vitest";
import { DlqInvalidStateError, DLQ_CURRENT_OUT } from "../../src/server/metrics/dlq";
import {
  OutboxRequeueError,
  requeueFeedFileByAbsolutePath,
  requeueOutboxFromTransientDlq,
} from "../../src/server/metrics/outboxRequeue";

const CURRENT = DLQ_CURRENT_OUT;

function liveTransient(overrides: Record<string, unknown> = {}) {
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
    payload: null,
    error_code: "TRANSIENT_EXHAUSTED",
    detail: "exhausted",
    attempt_count: 3,
    resubmit_event_id: null,
    related_dlq_id: null,
    mutated_by: null,
    in: new Date("2026-08-03T12:00:00.000Z"),
    out: CURRENT,
    ...overrides,
  };
}

describe("outbox requeue", () => {
  it("resets processed feed_file by absolute path", async () => {
    const query = vi.fn(async () => ({ rows: [{ id: 42 }] }));
    await expect(
      requeueFeedFileByAbsolutePath({ query } as never, "/farther-feed/staging/a.zip/CLT-1.json"),
    ).resolves.toBe(42);
    expect(query.mock.calls[0][1][0]).toBe("/farther-feed/staging/a.zip/CLT-1.json");
  });

  it("throws when no processed feed_file matches", async () => {
    const query = vi.fn(async () => ({ rows: [] }));
    await expect(
      requeueFeedFileByAbsolutePath({ query } as never, "/missing.json"),
    ).rejects.toBeInstanceOf(OutboxRequeueError);
  });

  it("requeues TRANSIENT_EXHAUSTED and marks DLQ processed", async () => {
    const live = liveTransient();
    const next = liveTransient({
      id: 11,
      version_number: 2,
      status: "PROCESSED",
      in: new Date("2026-08-03T13:00:00.000Z"),
    });
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql === "BEGIN" || sql === "COMMIT" || sql === "ROLLBACK") return { rows: [] };
        if (sql.includes("FOR UPDATE")) return { rows: [live] };
        if (sql.includes("SELECT NOW()")) {
          return { rows: [{ now: new Date("2026-08-03T13:00:00.000Z") }] };
        }
        if (sql.trimStart().startsWith("UPDATE ops.feed_dlq")) {
          return { rowCount: 1, rows: [] };
        }
        if (sql.trimStart().startsWith("INSERT INTO ops.feed_dlq")) {
          return { rows: [next] };
        }
        return { rows: [] };
      }),
      release: vi.fn(),
    };
    const db = {
      connect: vi.fn(async () => client),
      query: vi.fn(async (sql: string) => {
        if (sql.includes("FROM ops.feed_dlq") && sql.includes("dlq_id = $1")) {
          return { rows: [live] };
        }
        if (sql.includes("UPDATE ops.feed_file")) {
          return { rows: [{ id: 99 }] };
        }
        return { rows: [] };
      }),
    };

    const result = await requeueOutboxFromTransientDlq(db as never, 7, "ops-admin");
    expect(result.feedFileId).toBe(99);
    expect(result.entry.status).toBe("PROCESSED");
  });

  it("rejects non-transient DLQ codes", async () => {
    const live = liveTransient({ error_code: "MALFORMED_JSON" });
    const db = {
      query: vi.fn(async () => ({ rows: [live] })),
      connect: vi.fn(),
    };
    await expect(requeueOutboxFromTransientDlq(db as never, 7, "ops-admin")).rejects.toBeInstanceOf(
      DlqInvalidStateError,
    );
  });
});
