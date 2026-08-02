import type { KafkaSnapshot } from "../../shared/types.js";
import type { ConnectClient } from "../connect.js";
import type { Db } from "../db.js";
import type { KafkaMetricsClient } from "../kafka.js";
import { computePublishLag, sumTopicMessages } from "./lag.js";

export async function fetchKafkaSnapshot(
  db: Db,
  connect: ConnectClient,
  kafka: KafkaMetricsClient,
  topic: string,
  connectorName: string,
): Promise<KafkaSnapshot> {
  const [feedRes, status, jdbcOffset, partitionEndOffsets] = await Promise.all([
    db.query<{ max_id: string | null; total: string }>(
      `SELECT MAX(id)::text AS max_id, COUNT(*)::text AS total FROM ops.feed_file`,
    ),
    connect.fetchStatus(),
    connect.fetchIncrementingOffset(),
    kafka.fetchPartitionEndOffsets(),
  ]);

  const maxFeedFileId = Number(feedRes.rows[0]?.max_id ?? 0);
  const feedFileTotal = Number(feedRes.rows[0]?.total ?? 0);
  const topicMessages = sumTopicMessages(partitionEndOffsets);
  const consumerGroups = await kafka.fetchConsumerGroupLags(partitionEndOffsets);
  const consumerLagTotal = consumerGroups.reduce((sum, g) => sum + g.lag, 0);

  return {
    topic,
    connectorName,
    connectorState: status.connectorState,
    taskState: status.taskState,
    maxFeedFileId,
    jdbcIncrementingOffset: jdbcOffset,
    publishLag: computePublishLag(
      maxFeedFileId,
      jdbcOffset,
      feedFileTotal,
      topicMessages,
    ),
    partitionEndOffsets,
    topicMessages,
    consumerGroups,
    consumerLagTotal,
  };
}
