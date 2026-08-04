import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  DlqInvalidStateError,
  DlqNotFoundError,
  type DlqEntry,
} from "../../src/server/metrics/dlq";

vi.mock("../../src/server/metrics/dlq.js", async () => {
  const actual = await vi.importActual<typeof import("../../src/server/metrics/dlq.js")>(
    "../../src/server/metrics/dlq.js",
  );
  return {
    ...actual,
    fetchLiveDlqEntries: vi.fn(),
    markDlqResubmitted: vi.fn(),
  };
});

vi.mock("../../src/server/zip.js", () => ({
  writeLandingZip: vi.fn(),
}));

vi.mock("../../src/server/ingest.js", () => ({
  postFeedArrived: vi.fn(),
}));

import { postFeedArrived } from "../../src/server/ingest.js";
import { fetchLiveDlqEntries, markDlqResubmitted } from "../../src/server/metrics/dlq.js";
import {
  ResubmitIngestError,
  ResubmitValidationError,
  resolveClientId,
  resubmitRepairedDlqs,
} from "../../src/server/resubmit.js";
import { writeLandingZip } from "../../src/server/zip.js";

function repairedEntry(overrides: Partial<DlqEntry> = {}): DlqEntry {
  return {
    id: 1,
    dlqId: 7,
    versionNumber: 2,
    status: "REPAIRED",
    recordedAt: "2026-08-03T12:00:00.000Z",
    clientId: "CLT-1",
    eventId: "evt-old",
    webhookEventId: 3,
    zipFileName: "old.zip",
    fileName: "CLT-1.json",
    absolutePath: "/staging/old.zip/CLT-1.json",
    payload: '{"client_id":"CLT-1","accounts":[]}',
    errorCode: "MALFORMED_JSON",
    detail: "fixed",
    attemptCount: 1,
    resubmitEventId: null,
    relatedDlqId: null,
    mutatedBy: null,
    inAt: "2026-08-03T12:00:00.000Z",
    outAt: "9999-12-31T23:59:59.000Z",
    ...overrides,
  };
}

beforeEach(() => {
  vi.mocked(fetchLiveDlqEntries).mockReset();
  vi.mocked(markDlqResubmitted).mockReset();
  vi.mocked(writeLandingZip).mockReset();
  vi.mocked(postFeedArrived).mockReset();
});

describe("resolveClientId", () => {
  it("throws when client id cannot be resolved", () => {
    expect(() =>
      resolveClientId({ clientId: null, fileName: "readme.txt", payload: "{not-json" }),
    ).toThrow(ResubmitValidationError);
  });
});

describe("resubmitRepairedDlqs", () => {
  it("writes landing zip, posts webhook, and marks each DLQ RESUBMITTED", async () => {
    const live = repairedEntry();
    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([live]);
    vi.mocked(writeLandingZip).mockResolvedValue({
      absolutePath: "/farther-feed/landing/resubmit.zip",
      checksum: "ab".repeat(32),
      eventId: "evt-new",
      zipFileName: "resubmit.zip",
    });
    vi.mocked(postFeedArrived).mockResolvedValue({
      ok: true,
      status: 202,
      body: { status: "accepted" },
    });
    const marked = repairedEntry({
      status: "RESUBMITTED",
      versionNumber: 3,
      resubmitEventId: "evt-new",
    });
    vi.mocked(markDlqResubmitted).mockResolvedValue(marked);

    const result = await resubmitRepairedDlqs({
      db: {} as never,
      landingDir: "/farther-feed/landing",
      ingestApiBaseUrl: "http://ingest-api:8080",
      accessToken: "tok",
      dlqIds: [7, 7],
      mutatedBy: "ops-admin",
    });

    expect(fetchLiveDlqEntries).toHaveBeenCalledWith({}, [7]);
    expect(writeLandingZip).toHaveBeenCalledWith(
      "/farther-feed/landing",
      expect.arrayContaining([
        expect.objectContaining({ name: "CLT-1.json" }),
      ]),
    );
    expect(postFeedArrived).toHaveBeenCalledWith(
      expect.objectContaining({
        eventId: "evt-new",
        accessToken: "tok",
        absolutePath: "/farther-feed/landing/resubmit.zip",
      }),
    );
    expect(markDlqResubmitted).toHaveBeenCalledWith(
      {},
      7,
      expect.objectContaining({
        eventId: "evt-new",
        fileName: "CLT-1.json",
        zipFileName: "resubmit.zip",
        mutatedBy: "ops-admin",
      }),
    );
    expect(result.eventId).toBe("evt-new");
    expect(result.entries).toEqual([marked]);
  });

  it("rejects empty selection and missing / non-REPAIRED / empty payload rows", async () => {
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: null,
        dlqIds: [],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toBeInstanceOf(ResubmitValidationError);

    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([repairedEntry()]);
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: null,
        dlqIds: [7, 8],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toBeInstanceOf(DlqNotFoundError);

    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([repairedEntry({ status: "NEW" })]);
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: null,
        dlqIds: [7],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toBeInstanceOf(DlqInvalidStateError);

    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([repairedEntry({ payload: "  " })]);
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: null,
        dlqIds: [7],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toBeInstanceOf(ResubmitValidationError);
  });

  it("rejects duplicate client_ids and ingest failures", async () => {
    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([
      repairedEntry({ dlqId: 7, clientId: "CLT-1" }),
      repairedEntry({
        dlqId: 8,
        clientId: null,
        fileName: "CLT-1.json",
        payload: '{"client_id":"CLT-1"}',
      }),
    ]);
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: null,
        dlqIds: [7, 8],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toThrow(/Duplicate client_id/);

    vi.mocked(fetchLiveDlqEntries).mockResolvedValue([repairedEntry()]);
    vi.mocked(writeLandingZip).mockResolvedValue({
      absolutePath: "/l/a.zip",
      checksum: "ab".repeat(32),
      eventId: "evt-x",
      zipFileName: "a.zip",
    });
    vi.mocked(postFeedArrived).mockResolvedValue({
      ok: false,
      status: 400,
      body: { status: "rejected" },
    });
    await expect(
      resubmitRepairedDlqs({
        db: {} as never,
        landingDir: "/l",
        ingestApiBaseUrl: "http://i",
        accessToken: "tok",
        dlqIds: [7],
        mutatedBy: "ops-admin",
      }),
    ).rejects.toBeInstanceOf(ResubmitIngestError);
  });
});
