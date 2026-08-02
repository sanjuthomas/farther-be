import { Kafka, type Admin } from "kafkajs";
import type { AppConfig } from "./config.js";
import type { ConsumerGroupLag, PartitionOffset } from "../shared/types.js";
import { computePartitionLag } from "./metrics/lag.js";

export type KafkaMetricsClient = {
  fetchPartitionEndOffsets: () => Promise<PartitionOffset[]>;
  fetchConsumerGroupLags: (
    endOffsets: PartitionOffset[],
  ) => Promise<ConsumerGroupLag[]>;
  disconnect: () => Promise<void>;
};

export function createKafkaMetricsClient(config: AppConfig): KafkaMetricsClient {
  const kafka = new Kafka({
    clientId: "ops-console",
    brokers: config.kafkaBootstrapServers.split(",").map((b) => b.trim()),
  });
  let admin: Admin | null = null;

  async function getAdmin(): Promise<Admin> {
    if (!admin) {
      admin = kafka.admin();
      await admin.connect();
    }
    return admin;
  }

  return {
    async fetchPartitionEndOffsets(): Promise<PartitionOffset[]> {
      const a = await getAdmin();
      const offsets = await a.fetchTopicOffsets(config.kafkaTopic);
      return offsets
        .map((o) => ({
          partition: o.partition,
          endOffset: o.offset,
        }))
        .sort((x, y) => x.partition - y.partition);
    },

    async fetchConsumerGroupLags(
      endOffsets: PartitionOffset[],
    ): Promise<ConsumerGroupLag[]> {
      const a = await getAdmin();
      const groups = await a.listGroups();
      const endByPartition = new Map(
        endOffsets.map((p) => [p.partition, BigInt(p.endOffset)]),
      );

      const results: ConsumerGroupLag[] = [];
      for (const g of groups.groups) {
        // Skip Connect internal groups
        if (g.groupId.startsWith("farther-connect") || g.groupId.includes("connect-")) {
          continue;
        }

        let described;
        try {
          described = await a.fetchOffsets({
            groupId: g.groupId,
            topics: [config.kafkaTopic],
          });
        } catch {
          continue;
        }

        const topicOffsets = described.find((t) => t.topic === config.kafkaTopic);
        if (!topicOffsets || topicOffsets.partitions.length === 0) {
          continue;
        }

        const partitions = topicOffsets.partitions.map((p) => {
          const end = endByPartition.get(p.partition) ?? 0n;
          const committed =
            p.offset === "-1" || p.offset === undefined ? null : BigInt(p.offset);
          const lag = computePartitionLag(end, committed);
          return {
            partition: p.partition,
            endOffset: end.toString(),
            committedOffset: committed === null ? null : committed.toString(),
            lag,
          };
        });

        const lag = partitions.reduce((sum, p) => sum + p.lag, 0);
        // Only include groups that have offsets on this topic.
        if (partitions.some((p) => p.committedOffset !== null) || lag > 0) {
          results.push({ groupId: g.groupId, lag, partitions });
        }
      }

      return results.sort((a, b) => a.groupId.localeCompare(b.groupId));
    },

    async disconnect(): Promise<void> {
      if (admin) {
        await admin.disconnect();
        admin = null;
      }
    },
  };
}
