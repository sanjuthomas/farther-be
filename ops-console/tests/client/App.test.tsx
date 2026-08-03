import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../src/client/App";
import { sampleOverview } from "../helpers";

vi.mock("../../src/client/api", () => ({
  fetchPublicConfig: vi.fn(),
  fetchOverview: vi.fn(),
  fetchDlqList: vi.fn(),
  fetchDlqDetail: vi.fn(),
  saveDlqPayload: vi.fn(),
  resubmitDlqs: vi.fn(),
}));

vi.mock("../../src/client/auth", async () => {
  const actual = await vi.importActual<typeof import("../../src/client/auth")>(
    "../../src/client/auth",
  );
  return {
    ...actual,
    beginLogin: vi.fn(async () => undefined),
    logout: vi.fn(async () => undefined),
    completeLoginIfNeeded: vi.fn(async () => null),
    loadTokens: vi.fn(() => null),
  };
});

import { fetchDlqList, fetchOverview, fetchPublicConfig } from "../../src/client/api";
import { beginLogin, completeLoginIfNeeded, loadTokens } from "../../src/client/auth";

afterEach(() => {
  vi.restoreAllMocks();
  vi.mocked(fetchPublicConfig).mockReset();
  vi.mocked(fetchOverview).mockReset();
  vi.mocked(fetchDlqList).mockReset();
  vi.mocked(completeLoginIfNeeded).mockReset();
  vi.mocked(loadTokens).mockReset();
  vi.mocked(beginLogin).mockReset();
  window.location.hash = "";
});

describe("App", () => {
  it("shows sign-in when auth required and no tokens", async () => {
    vi.mocked(fetchPublicConfig).mockResolvedValue({
      keycloakIssuer: "http://kc",
      keycloakClientId: "ops-console",
      authDisabled: false,
    });
    vi.mocked(completeLoginIfNeeded).mockResolvedValue(null);
    vi.mocked(loadTokens).mockReturnValue(null);

    render(<App />);
    expect(await screen.findByText("Farther Ops Console")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(beginLogin).toHaveBeenCalled();
  });

  it("renders overview when auth disabled", async () => {
    vi.mocked(fetchPublicConfig).mockResolvedValue({
      keycloakIssuer: "http://kc",
      keycloakClientId: "ops-console",
      authDisabled: true,
    });
    vi.mocked(fetchOverview).mockResolvedValue(sampleOverview());
    vi.mocked(loadTokens).mockReturnValue(null);

    render(<App />);
    await waitFor(() => expect(screen.getByText("Arrival")).toBeTruthy());
    expect(screen.getByText("Staging")).toBeTruthy();
    expect(screen.getByText("Kafka")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(fetchOverview).toHaveBeenCalled();
  });

  it("navigates to the DLQ page", async () => {
    vi.mocked(fetchPublicConfig).mockResolvedValue({
      keycloakIssuer: "http://kc",
      keycloakClientId: "ops-console",
      authDisabled: true,
    });
    vi.mocked(fetchOverview).mockResolvedValue(sampleOverview());
    vi.mocked(fetchDlqList).mockResolvedValue({
      total: 2,
      last1h: 2,
      last24h: 2,
      byStatus: { NEW: 1, REPAIRED: 1, RESUBMITTED: 0, PROCESSED: 0, ERRORED: 0 },
      byErrorCode: { MALFORMED_JSON: 2 },
      entries: [
        {
          id: 10,
          dlqId: 7,
          versionNumber: 1,
          status: "NEW",
          recordedAt: "2026-08-03T12:00:00.000Z",
          clientId: "CLT-1",
          eventId: "evt-1",
          webhookEventId: 3,
          zipFileName: "a.zip",
          fileName: "CLT-1.json",
          absolutePath: "/x/CLT-1.json",
          payload: "{}",
          errorCode: "MALFORMED_JSON",
          detail: "bad",
          kafkaTopic: "portfolio",
          kafkaPartition: 0,
          kafkaOffset: 1,
          attemptCount: 1,
          resubmitEventId: null,
          relatedDlqId: null,
          inAt: "2026-08-03T12:00:00.000Z",
          outAt: "9999-12-31T23:59:59.000Z",
        },
        {
          id: 11,
          dlqId: 8,
          versionNumber: 2,
          status: "REPAIRED",
          recordedAt: "2026-08-03T13:00:00.000Z",
          clientId: "CLT-2",
          eventId: "evt-2",
          webhookEventId: 4,
          zipFileName: "b.zip",
          fileName: "CLT-2.json",
          absolutePath: "/x/CLT-2.json",
          payload: "{}",
          errorCode: "MALFORMED_JSON",
          detail: "fixed",
          kafkaTopic: "portfolio",
          kafkaPartition: 0,
          kafkaOffset: 2,
          attemptCount: 1,
          resubmitEventId: null,
          relatedDlqId: null,
          inAt: "2026-08-03T13:00:00.000Z",
          outAt: "9999-12-31T23:59:59.000Z",
        },
      ],
    });
    vi.mocked(loadTokens).mockReturnValue(null);

    window.location.hash = "#/dlq";
    render(<App />);
    expect(await screen.findByText("Dead-letter queue")).toBeTruthy();
    expect(fetchDlqList).toHaveBeenCalled();
    expect(screen.getByText("CLT-1")).toBeTruthy();
    expect(screen.getByLabelText("Select DLQ 8")).toBeTruthy();
    expect(screen.queryByLabelText("Select DLQ 7")).toBeNull();
    await userEvent.click(screen.getByLabelText("Select DLQ 8"));
    expect(screen.getByText("1 repaired selected")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Resubmit selected" })).toBeTruthy();
  });

  it("surfaces boot errors", async () => {
    vi.mocked(fetchPublicConfig).mockRejectedValue(new Error("config down"));
    vi.mocked(loadTokens).mockReturnValue(null);
    render(<App />);
    expect(await screen.findByText("config down")).toBeTruthy();
  });
});
