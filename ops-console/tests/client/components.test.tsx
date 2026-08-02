import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ArrivalPanel } from "../../src/client/components/ArrivalPanel";
import { KafkaPanel } from "../../src/client/components/KafkaPanel";
import { PortfolioPanel } from "../../src/client/components/PortfolioPanel";
import { StagingPanel } from "../../src/client/components/StagingPanel";
import { Stat } from "../../src/client/components/Stat";
import { sampleOverview } from "../helpers";

describe("panels", () => {
  it("renders arrival staging kafka portfolio and stat", () => {
    const overview = sampleOverview();
    overview.kafka.consumerGroups = [
      {
        groupId: "etl",
        lag: 2,
        partitions: [
          { partition: 0, endOffset: "1", committedOffset: "0", lag: 1 },
          { partition: 1, endOffset: "1", committedOffset: "0", lag: 1 },
        ],
      },
    ];
    overview.kafka.consumerLagTotal = 2;
    overview.kafka.publishLag = 10;
    overview.arrival.byStatus.PROCESSING = 1;
    overview.arrival.oldestProcessingAgeSeconds = 400;
    overview.staging.processingClaims = 1;

    render(<ArrivalPanel data={overview.arrival} />);
    expect(screen.getByText("Arrival")).toBeTruthy();
    expect(screen.getByText("ACCEPTED")).toBeTruthy();

    render(<StagingPanel data={overview.staging} />);
    expect(screen.getByText("Staging")).toBeTruthy();
    expect(screen.getByText("CLT-10001")).toBeTruthy();

    render(<KafkaPanel data={overview.kafka} />);
    expect(screen.getByText("Kafka")).toBeTruthy();
    expect(screen.getByText("etl")).toBeTruthy();

    render(<PortfolioPanel data={overview.portfolio} />);
    expect(screen.getByText("Portfolio")).toBeTruthy();
    expect(screen.getByText("ADV-0002")).toBeTruthy();

    render(<Stat label="X" value={1} tone="ok" />);
    expect(screen.getByText("X")).toBeTruthy();
  });
});
