import { beforeEach, describe, expect, it, vi } from "vitest";

const connect = vi.fn(async () => undefined);
const disconnect = vi.fn(async () => undefined);
const fetchTopicOffsets = vi.fn();
const listGroups = vi.fn();
const fetchOffsets = vi.fn();

vi.mock("kafkajs", () => ({
  Kafka: class {
    admin() {
      return {
        connect,
        disconnect,
        fetchTopicOffsets,
        listGroups,
        fetchOffsets,
      };
    }
  },
}));

import { createKafkaMetricsClient } from "../../src/server/kafka";
import { testConfig } from "../helpers";

describe("createKafkaMetricsClient", () => {
  beforeEach(() => {
    connect.mockClear();
    disconnect.mockClear();
    fetchTopicOffsets.mockReset();
    listGroups.mockReset();
    fetchOffsets.mockReset();
  });

  it("returns sorted partition end offsets", async () => {
    fetchTopicOffsets.mockResolvedValue([
      { partition: 1, offset: "3" },
      { partition: 0, offset: "9" },
    ]);
    const client = createKafkaMetricsClient(testConfig());
    await expect(client.fetchPartitionEndOffsets()).resolves.toEqual([
      { partition: 0, endOffset: "9" },
      { partition: 1, endOffset: "3" },
    ]);
    expect(connect).toHaveBeenCalled();
  });

  it("computes lag for configured consumer groups only", async () => {
    fetchOffsets.mockImplementation(async ({ groupId }: { groupId: string }) => {
      if (groupId === "broken") {
        throw new Error("nope");
      }
      if (groupId === "empty-group") {
        return [{ topic: "other", partitions: [] }];
      }
      return [
        {
          topic: "portfolio",
          partitions: [
            { partition: 0, offset: "2" },
            { partition: 1, offset: "-1" },
          ],
        },
      ];
    });

    const client = createKafkaMetricsClient(
      testConfig({
        kafkaConsumerGroups: [
          "farther-connect",
          "etl-workers",
          "empty-group",
          "broken",
        ],
      }),
    );
    const lags = await client.fetchConsumerGroupLags([
      { partition: 0, endOffset: "5" },
      { partition: 1, endOffset: "4" },
    ]);
    expect(listGroups).not.toHaveBeenCalled();
    expect(fetchOffsets).toHaveBeenCalledTimes(3);
    expect(lags).toHaveLength(1);
    expect(lags[0]?.groupId).toBe("etl-workers");
    expect(lags[0]?.lag).toBe(3 + 4);

    await client.disconnect();
    expect(disconnect).toHaveBeenCalled();
    await client.disconnect();
  });
});
