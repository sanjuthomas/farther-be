import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DlqDetailSnapshot, DlqEntry, DlqListSnapshot } from "../../src/shared/types";

vi.mock("../../src/client/api", () => ({
  fetchDlqList: vi.fn(),
  fetchDlqDetail: vi.fn(),
  saveDlqPayload: vi.fn(),
  resubmitDlqs: vi.fn(),
  requeueDlqOutbox: vi.fn(),
  retryDlqStaging: vi.fn(),
}));

vi.mock("../../src/client/auth", async () => {
  const actual = await vi.importActual<typeof import("../../src/client/auth")>(
    "../../src/client/auth",
  );
  return {
    ...actual,
    ensureFreshTokens: vi.fn(async () => ({
      accessToken: "tok",
      refreshToken: "r",
      expiresAt: Date.now() + 60_000,
    })),
  };
});

import {
  fetchDlqDetail,
  fetchDlqList,
  requeueDlqOutbox,
  resubmitDlqs,
  retryDlqStaging,
  saveDlqPayload,
} from "../../src/client/api";
import { DlqDetailPage, DlqListPage } from "../../src/client/components/DlqPage";

const config = {
  keycloakIssuer: "http://kc",
  keycloakClientId: "ops-console",
  authDisabled: true,
};

function entry(overrides: Partial<DlqEntry> = {}): DlqEntry {
  return {
    id: 1,
    dlqId: 7,
    versionNumber: 1,
    status: "NEW",
    recordedAt: "2026-08-03T12:00:00.000Z",
    clientId: "CLT-1",
    eventId: "evt-1",
    webhookEventId: 3,
    zipFileName: "a.zip",
    fileName: "CLT-1.json",
    absolutePath: "/farther-feed/staging/a.zip/CLT-1.json",
    payload: '{"client_id":"CLT-1"}',
    errorCode: "MALFORMED_JSON",
    detail: "bad json",
    attemptCount: 1,
    resubmitEventId: null,
    relatedDlqId: null,
    mutatedBy: null,
    inAt: "2026-08-03T12:00:00.000Z",
    outAt: "9999-12-31T23:59:59.000Z",
    ...overrides,
  };
}

function listSnap(entries: DlqEntry[]): DlqListSnapshot {
  const byStatus = {
    NEW: 0,
    REPAIRED: 0,
    RESUBMITTED: 0,
    PROCESSED: 0,
    ERRORED: 0,
  };
  for (const e of entries) {
    byStatus[e.status] += 1;
  }
  return {
    total: entries.length,
    last1h: entries.length,
    last24h: entries.length,
    byStatus,
    byErrorCode: { MALFORMED_JSON: entries.length },
    entries,
  };
}

afterEach(() => {
  cleanup();
  vi.mocked(fetchDlqList).mockReset();
  vi.mocked(fetchDlqDetail).mockReset();
  vi.mocked(saveDlqPayload).mockReset();
  vi.mocked(resubmitDlqs).mockReset();
  vi.mocked(requeueDlqOutbox).mockReset();
  vi.mocked(retryDlqStaging).mockReset();
});

describe("DlqListPage", () => {
  it("lists entries, sorts by DLQ id, selects repaired rows, and resubmits", async () => {
    const user = userEvent.setup();
    const repaired = entry({ dlqId: 8, status: "REPAIRED", versionNumber: 2 });
    const errored = entry({
      dlqId: 9,
      status: "ERRORED",
      relatedDlqId: 99,
      errorCode: "TOTAL_VALUE",
    });
    vi.mocked(fetchDlqList).mockResolvedValue(listSnap([entry(), repaired, errored]));
    vi.mocked(resubmitDlqs).mockResolvedValue({
      eventId: "evt-resub",
      zipFileName: "resub.zip",
      absolutePath: "/landing/resub.zip",
      entries: [entry({ dlqId: 8, status: "RESUBMITTED" })],
    });

    const onOpenEntry = vi.fn();
    render(<DlqListPage config={config} tokens={null} onOpenEntry={onOpenEntry} />);

    expect(await screen.findByText("Dead-letter queue")).toBeTruthy();
    expect(screen.getByText("Live cases")).toBeTruthy();
    expect(screen.getAllByText("MALFORMED_JSON").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "DLQ" }));
    const rows = screen.getAllByRole("row");
    // header + 3 data rows; after sort by dlqId asc first data row is 7
    expect(within(rows[1]!).getByText("7")).toBeTruthy();

    const related = screen.getByRole("button", { name: "99" });
    await user.click(related);
    expect(onOpenEntry).toHaveBeenCalledWith(99);

    await user.click(screen.getByLabelText("Select DLQ 8"));
    expect(screen.getByText("1 repaired selected")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Resubmit selected" }));
    await waitFor(() => expect(resubmitDlqs).toHaveBeenCalledWith(null, true, [8]));
    expect(await screen.findByText(/Resubmitted 1 case/)).toBeTruthy();

    await user.click(screen.getAllByRole("button", { name: "Open" })[0]!);
    expect(onOpenEntry).toHaveBeenCalled();
  });

  it("shows fetch errors", async () => {
    vi.mocked(fetchDlqList).mockRejectedValue(new Error("boom"));
    render(<DlqListPage config={config} tokens={null} onOpenEntry={vi.fn()} />);
    expect(await screen.findByText("boom")).toBeTruthy();
  });
});

describe("DlqDetailPage", () => {
  it("loads detail, saves repaired payload, and requeues transient DLQ", async () => {
    const user = userEvent.setup();
    const detail: DlqDetailSnapshot = {
      entry: entry({
        status: "NEW",
        errorCode: "TRANSIENT_EXHAUSTED",
        detail: "exhausted attempts",
      }),
      versions: [
        {
          versionNumber: 1,
          status: "NEW",
          inAt: "2026-08-03T12:00:00.000Z",
          outAt: "9999-12-31T23:59:59.000Z",
          errorCode: "TRANSIENT_EXHAUSTED",
          relatedDlqId: null,
          mutatedBy: null,
          live: true,
        },
      ],
    };
    vi.mocked(fetchDlqDetail).mockResolvedValue(detail);
    vi.mocked(requeueDlqOutbox).mockResolvedValue({
      feedFileId: 42,
      entry: entry({ status: "PROCESSED", errorCode: "TRANSIENT_EXHAUSTED" }),
      versions: detail.versions,
    });

    const onBack = vi.fn();
    render(
      <DlqDetailPage
        config={config}
        tokens={null}
        dlqId={7}
        onBack={onBack}
        onOpenEntry={vi.fn()}
      />,
    );

    expect(await screen.findByText("DLQ #7")).toBeTruthy();
    const requeueBtn = screen.getByRole("button", { name: "Requeue outbox" });
    expect(requeueBtn).toBeTruthy();
    // Save disabled for TRANSIENT_EXHAUSTED
    expect(
      (screen.getByRole("button", { name: "Save repaired" }) as HTMLButtonElement).disabled,
    ).toBe(true);

    await user.click(requeueBtn);
    await waitFor(() => expect(requeueDlqOutbox).toHaveBeenCalledWith(null, true, 7));
    expect(await screen.findByText(/Requeued feed_file id=42/)).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "← Back to DLQ list" }));
    expect(onBack).toHaveBeenCalled();
  });

  it("retries staging for STAGING_FAILED rows", async () => {
    const user = userEvent.setup();
    const detail: DlqDetailSnapshot = {
      entry: entry({
        status: "NEW",
        errorCode: "STAGING_FAILED",
        payload: null,
        clientId: null,
        fileName: null,
        absolutePath: "/farther-feed/landing/feed.zip",
        attemptCount: 3,
      }),
      versions: [
        {
          versionNumber: 1,
          status: "NEW",
          inAt: "2026-08-03T12:00:00.000Z",
          outAt: "9999-12-31T23:59:59.000Z",
          errorCode: "STAGING_FAILED",
          relatedDlqId: null,
          mutatedBy: null,
          live: true,
        },
      ],
    };
    vi.mocked(fetchDlqDetail).mockResolvedValue(detail);
    vi.mocked(retryDlqStaging).mockResolvedValue({
      webhookEventId: 3,
      entry: entry({ status: "PROCESSED", errorCode: "STAGING_FAILED", payload: null }),
      versions: detail.versions,
    });

    render(
      <DlqDetailPage
        config={config}
        tokens={null}
        dlqId={7}
        onBack={vi.fn()}
        onOpenEntry={vi.fn()}
      />,
    );

    expect(await screen.findByText("DLQ #7")).toBeTruthy();
    const retryBtn = screen.getByRole("button", { name: "Retry staging" });
    expect(retryBtn).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Save repaired" }) as HTMLButtonElement).disabled,
    ).toBe(true);

    await user.click(retryBtn);
    await waitFor(() => expect(retryDlqStaging).toHaveBeenCalledWith(null, true, 7));
    expect(await screen.findByText(/Reset webhook_event id=3 to ACCEPTED/)).toBeTruthy();
  });

  it("saves a repaired JSON payload for poison rows", async () => {
    const user = userEvent.setup();
    const detail: DlqDetailSnapshot = {
      entry: entry({ status: "NEW", payload: '{"client_id":"CLT-1"}' }),
      versions: [
        {
          versionNumber: 1,
          status: "NEW",
          inAt: "2026-08-03T12:00:00.000Z",
          outAt: "9999-12-31T23:59:59.000Z",
          errorCode: "MALFORMED_JSON",
          relatedDlqId: null,
          mutatedBy: null,
          live: true,
        },
      ],
    };
    vi.mocked(fetchDlqDetail).mockResolvedValue(detail);
    vi.mocked(saveDlqPayload).mockResolvedValue({
      entry: entry({ status: "REPAIRED", versionNumber: 2 }),
      versions: detail.versions,
    });

    render(
      <DlqDetailPage
        config={config}
        tokens={null}
        dlqId={7}
        onBack={vi.fn()}
        onOpenEntry={vi.fn()}
      />,
    );

    const editor = await screen.findByRole("textbox");
    await user.clear(editor);
    await user.paste('{"client_id":"CLT-1","ok":true}');
    await user.click(screen.getByRole("button", { name: "Save repaired" }));
    await waitFor(() =>
      expect(saveDlqPayload).toHaveBeenCalledWith(
        null,
        true,
        7,
        expect.stringContaining("CLT-1"),
      ),
    );
    expect(await screen.findByText(/Saved as version 2/)).toBeTruthy();
  });
});
