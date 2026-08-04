import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ArrivalPanel } from "../../src/client/components/ArrivalPanel";
import { OutboxPanel } from "../../src/client/components/OutboxPanel";
import { PortfolioPanel } from "../../src/client/components/PortfolioPanel";
import { StagingPanel } from "../../src/client/components/StagingPanel";
import { Stat } from "../../src/client/components/Stat";
import { sampleOverview } from "../helpers";

describe("panels", () => {
  it("renders arrival staging outbox portfolio and stat", () => {
    const overview = sampleOverview();
    overview.outbox.outboxLag = 10;
    overview.outbox.unprocessedCount = 10;
    overview.outbox.claimedCount = 2;
    overview.arrival.byStatus.PROCESSING = 1;
    overview.arrival.byStatus.FAILED = 1;
    overview.arrival.oldestProcessingAgeSeconds = 400;
    overview.arrival.failed = [
      {
        id: 9,
        eventId: "evt-failed",
        absolutePath: "/farther-feed/landing/bad.zip",
        attemptCount: 3,
        lastError: "Zip file not found",
        failedAt: "2026-08-02T03:00:00.000Z",
        recordedAt: "2026-08-02T02:50:00.000Z",
      },
    ];
    overview.staging.processingClaims = 1;

    render(<ArrivalPanel data={overview.arrival} />);
    expect(screen.getByText("Arrival")).toBeTruthy();
    expect(screen.getByText("ACCEPTED")).toBeTruthy();
    expect(screen.getByText("Failed zips")).toBeTruthy();
    expect(screen.getByText("Failed zip files (terminal)")).toBeTruthy();
    expect(screen.getByText("Zip file not found")).toBeTruthy();

    render(<StagingPanel data={overview.staging} />);
    expect(screen.getByText("Staging")).toBeTruthy();
    expect(screen.getByText("CLT-10001")).toBeTruthy();

    render(<OutboxPanel data={overview.outbox} />);
    expect(screen.getByText("Outbox")).toBeTruthy();
    expect(screen.getByText("Outbox lag")).toBeTruthy();
    expect(screen.getByText("Unprocessed")).toBeTruthy();
    expect(screen.getByText("Checksum skips (24h)")).toBeTruthy();

    overview.outbox.duplicatePayloadLast24h = 1;
    overview.outbox.recentDuplicatePayload = [
      {
        id: 42,
        clientId: "CLT-DUP",
        fileName: "CLT-DUP.json",
        payloadChecksum: "abcdef0123456789deadbeef",
        processedAt: "2026-08-04T14:00:00.000Z",
      },
    ];
    render(<OutboxPanel data={overview.outbox} />);
    expect(screen.getByText("Recent checksum skips")).toBeTruthy();
    expect(screen.getByText("CLT-DUP")).toBeTruthy();
    expect(screen.getByText("abcdef012345…")).toBeTruthy();

    render(<PortfolioPanel data={overview.portfolio} />);
    expect(screen.getByText("Portfolio")).toBeTruthy();
    expect(screen.getByText("ADV-0002")).toBeTruthy();

    render(<Stat label="X" value={1} tone="ok" />);
    expect(screen.getByText("X")).toBeTruthy();
  });
});
