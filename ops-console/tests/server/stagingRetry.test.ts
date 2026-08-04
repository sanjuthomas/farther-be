import { beforeEach, describe, expect, it, vi } from "vitest";
import { DlqInvalidStateError, DLQ_CURRENT_OUT } from "../../src/server/metrics/dlq";
import {
  resetFailedWebhookToAccepted,
  retryStagingFromFailedDlq,
  StagingRetryError,
} from "../../src/server/metrics/stagingRetry";

function liveRow(overrides: Record<string, unknown> = {}) {
  return {
    id: 10,
    dlq_id: 7,
    version_number: 1,
    status: "NEW",
    recorded_at: new Date("2026-08-03T12:00:00.000Z"),
    client_id: null,
    event_id: "evt-1",
    webhook_event_id: 9,
    zip_file_name: "feed.zip",
    file_name: null,
    absolute_path: "/farther-feed/landing/feed.zip",
    payload: null,
    error_code: "STAGING_FAILED",
    detail: "Zip entry escapes extract directory",
    attempt_count: 3,
    resubmit_event_id: null,
    related_dlq_id: null,
    mutated_by: null,
    in: new Date("2026-08-03T12:00:00.000Z"),
    out: DLQ_CURRENT_OUT,
    ...overrides,
  };
}

describe("staging retry", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("resets FAILED webhook to ACCEPTED", async () => {
    const query = vi.fn(async () => ({ rows: [{ id: 9 }] }));
    await expect(resetFailedWebhookToAccepted({ query } as never, 9)).resolves.toBe(9);
    expect(query).toHaveBeenCalledWith(
      expect.stringContaining("ACCEPTED"),
      [9],
    );
  });

  it("throws when webhook is not FAILED", async () => {
    const query = vi.fn(async () => ({ rows: [] }));
    await expect(resetFailedWebhookToAccepted({ query } as never, 9)).rejects.toBeInstanceOf(
      StagingRetryError,
    );
  });

  it("retries STAGING_FAILED and marks DLQ processed", async () => {
    const live = liveRow();
    const processed = {
      ...live,
      id: 11,
      version_number: 2,
      status: "PROCESSED",
    };
    const query = vi.fn(async (sql: string) => {
      if (sql.includes("FROM ops.feed_dlq") && sql.includes("dlq_id = $1")) {
        return { rows: [live] };
      }
      if (sql.includes("UPDATE ops.webhook_event")) {
        return { rows: [{ id: 9 }] };
      }
      return { rows: [] };
    });
    const connect = vi.fn(async () => ({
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
          return { rows: [processed] };
        }
        return { rows: [] };
      }),
      release: vi.fn(),
    }));

    const result = await retryStagingFromFailedDlq({ query, connect } as never, 7, "ops-admin");
    expect(result.webhookEventId).toBe(9);
    expect(result.entry.status).toBe("PROCESSED");
  });

  it("rejects non-STAGING_FAILED codes", async () => {
    const query = vi.fn(async () => ({ rows: [liveRow({ error_code: "TRANSIENT_EXHAUSTED" })] }));
    await expect(
      retryStagingFromFailedDlq({ query } as never, 7, "ops-admin"),
    ).rejects.toBeInstanceOf(DlqInvalidStateError);
  });
});
