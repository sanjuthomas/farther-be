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
    connectionTimeout: 3_000,
    requestTimeout: 3_000,
  });
  let admin: Admin | null = null;

  async function getAdmin(): Promise<Admin> {
    if (!admin) {
      admin = kafka.admin();
      await admin.connect();
    }
    return admin;
  }

  async function lagForGroup(
    a: Admin,
    groupId: string,
    endByPartition: Map<number, bigint>,
  ): Promise<ConsumerGroupLag | null> {
    let described;
    try {
      described = await a.fetchOffsets({
        groupId,
        topics: [config.kafkaTopic],
      });
    } catch {
      return null;
    }

    const topicOffsets = described.find((t) => t.topic === config.kafkaTopic);
    if (!topicOffsets || topicOffsets.partitions.length === 0) {
      return null;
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
    if (partitions.some((p) => p.committedOffset !== null) || lag > 0) {
      return { groupId, lag, partitions };
    }
    return null;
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
      const endByPartition = new Map(
        endOffsets.map((p) => [p.partition, BigInt(p.endOffset)]),
      );

      // Probe configured groups only (default: farther-etl). Avoid listGroups() —
      // scanning every cluster group serially made lag refresh feel stuck.
      const groupIds = config.kafkaConsumerGroups.filter(
        (id) =>
          id.length > 0 &&
          !id.startsWith("farther-connect") &&
          !id.includes("connect-"),
      );

      const settled = await Promise.all(
        groupIds.map((groupId) => lagForGroup(a, groupId, endByPartition)),
      );
      return settled
        .filter((g): g is ConsumerGroupLag => g !== null)
        .sort((a, b) => a.groupId.localeCompare(b.groupId));
    },

    async disconnect(): Promise<void> {
      if (admin) {
        await admin.disconnect();
        admin = null;
      }
    },
  };
}
