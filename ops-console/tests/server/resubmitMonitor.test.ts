import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DlqEntry } from "../../src/server/metrics/dlq";

vi.mock("../../src/server/metrics/dlq.js", async () => {
  const actual = await vi.importActual<typeof import("../../src/server/metrics/dlq.js")>(
    "../../src/server/metrics/dlq.js",
  );
  return {
    ...actual,
    fetchLiveResubmitted: vi.fn(),
    fetchWebhookStatus: vi.fn(),
    findNewDlqForResubmit: vi.fn(),
    markDlqErrored: vi.fn(),
    markDlqProcessed: vi.fn(),
    portfolioClientLoadedSince: vi.fn(),
  };
});

import {
  fetchLiveResubmitted,
  fetchWebhookStatus,
  findNewDlqForResubmit,
  markDlqErrored,
  markDlqProcessed,
  portfolioClientLoadedSince,
} from "../../src/server/metrics/dlq.js";
import { startResubmitMonitor } from "../../src/server/resubmitMonitor.js";

function resubmitted(overrides: Partial<DlqEntry> = {}): DlqEntry {
  return {
    id: 1,
    dlqId: 11,
    versionNumber: 3,
    status: "RESUBMITTED",
    recordedAt: "2026-08-03T12:00:00.000Z",
    clientId: "CLT-1",
    eventId: "evt-old",
    webhookEventId: 3,
    zipFileName: "r.zip",
    fileName: "CLT-1.json",
    absolutePath: "/l/r.zip",
    payload: '{"client_id":"CLT-1"}',
    errorCode: "MALFORMED_JSON",
    detail: "ok",
    attemptCount: 1,
    resubmitEventId: "evt-new",
    relatedDlqId: null,
    mutatedBy: null,
    inAt: "2026-08-03T12:00:00.000Z",
    outAt: "9999-12-31T23:59:59.000Z",
    ...overrides,
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(fetchLiveResubmitted).mockReset();
  vi.mocked(fetchWebhookStatus).mockReset();
  vi.mocked(findNewDlqForResubmit).mockReset();
  vi.mocked(markDlqErrored).mockReset();
  vi.mocked(markDlqProcessed).mockReset();
  vi.mocked(portfolioClientLoadedSince).mockReset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("startResubmitMonitor", () => {
  it("marks ERRORED when webhook FAILED", async () => {
    vi.mocked(fetchLiveResubmitted).mockResolvedValue([resubmitted()]);
    vi.mocked(fetchWebhookStatus).mockResolvedValue("FAILED");
    vi.mocked(markDlqErrored).mockResolvedValue(resubmitted({ status: "ERRORED" }));

    const monitor = startResubmitMonitor({
      opsDb: {} as never,
      portfolioDb: {} as never,
      intervalMs: 60_000,
    });
    await vi.waitFor(() => expect(markDlqErrored).toHaveBeenCalledWith({}, 11, null));
    monitor.stop();
  });

  it("marks ERRORED with related dlq when a NEW poison appears", async () => {
    vi.mocked(fetchLiveResubmitted).mockResolvedValue([resubmitted()]);
    vi.mocked(fetchWebhookStatus).mockResolvedValue("PROCESSED");
    vi.mocked(findNewDlqForResubmit).mockResolvedValue(99);
    vi.mocked(markDlqErrored).mockResolvedValue(
      resubmitted({ status: "ERRORED", relatedDlqId: 99 }),
    );

    const monitor = startResubmitMonitor({
      opsDb: {} as never,
      portfolioDb: {} as never,
      intervalMs: 60_000,
    });
    await vi.waitFor(() => expect(markDlqErrored).toHaveBeenCalledWith({}, 11, 99));
    monitor.stop();
  });

  it("marks PROCESSED when portfolio loaded since resubmit", async () => {
    vi.mocked(fetchLiveResubmitted).mockResolvedValue([resubmitted()]);
    vi.mocked(fetchWebhookStatus).mockResolvedValue("PROCESSED");
    vi.mocked(findNewDlqForResubmit).mockResolvedValue(null);
    vi.mocked(portfolioClientLoadedSince).mockResolvedValue(true);
    vi.mocked(markDlqProcessed).mockResolvedValue(resubmitted({ status: "PROCESSED" }));

    const monitor = startResubmitMonitor({
      opsDb: {} as never,
      portfolioDb: {} as never,
      intervalMs: 60_000,
    });
    await vi.waitFor(() => expect(markDlqProcessed).toHaveBeenCalledWith({}, 11));
    expect(portfolioClientLoadedSince).toHaveBeenCalledWith(
      {},
      "CLT-1",
      new Date("2026-08-03T12:00:00.000Z"),
    );
    monitor.stop();
  });

  it("skips entries without event or client id and swallows per-entry errors", async () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.mocked(fetchLiveResubmitted).mockResolvedValue([
      resubmitted({ resubmitEventId: null, eventId: null }),
      resubmitted({
        dlqId: 12,
        clientId: null,
        fileName: null,
        payload: "not-json",
        resubmitEventId: "evt-x",
      }),
      resubmitted({ dlqId: 13, resubmitEventId: "evt-y" }),
    ]);
    vi.mocked(fetchWebhookStatus).mockRejectedValue(new Error("db down"));

    const monitor = startResubmitMonitor({
      opsDb: {} as never,
      portfolioDb: {} as never,
      intervalMs: 60_000,
    });
    await vi.waitFor(() => expect(errSpy).toHaveBeenCalled());
    expect(markDlqProcessed).not.toHaveBeenCalled();
    expect(markDlqErrored).not.toHaveBeenCalled();
    monitor.stop();
  });

  it("runs again on interval", async () => {
    vi.mocked(fetchLiveResubmitted).mockResolvedValue([]);
    const monitor = startResubmitMonitor({
      opsDb: {} as never,
      portfolioDb: {} as never,
      intervalMs: 1000,
    });
    await vi.waitFor(() => expect(fetchLiveResubmitted).toHaveBeenCalledTimes(1));
    await vi.advanceTimersByTimeAsync(1000);
    await vi.waitFor(() => expect(fetchLiveResubmitted).toHaveBeenCalledTimes(2));
    monitor.stop();
  });
});
