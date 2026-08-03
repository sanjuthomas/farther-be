import type { KafkaSnapshot } from "../../shared/types.js";
import type { Db } from "../db.js";
import type { KafkaMetricsClient } from "../kafka.js";
import { computePublishLag, sumTopicMessages } from "./lag.js";

export async function fetchKafkaSnapshot(
  db: Db,
  kafka: KafkaMetricsClient,
  topic: string,
): Promise<KafkaSnapshot> {
  const [feedRes, partitionEndOffsets] = await Promise.all([
    db.query<{ max_id: string | null; total: string; unpublished: string }>(
      `SELECT MAX(id)::text AS max_id,
              COUNT(*)::text AS total,
              COUNT(*) FILTER (WHERE published_at IS NULL)::text AS unpublished
         FROM ops.feed_file`,
    ),
    kafka.fetchPartitionEndOffsets(),
  ]);

  const maxFeedFileId = Number(feedRes.rows[0]?.max_id ?? 0);
  const feedFileTotal = Number(feedRes.rows[0]?.total ?? 0);
  const unpublished = Number(feedRes.rows[0]?.unpublished ?? 0);
  const topicMessages = sumTopicMessages(partitionEndOffsets);
  const consumerGroups = await kafka.fetchConsumerGroupLags(partitionEndOffsets);
  const consumerLagTotal = consumerGroups.reduce((sum, g) => sum + g.lag, 0);

  return {
    topic,
    maxFeedFileId,
    feedFileTotal,
    unpublishedCount: unpublished,
    publishLag: computePublishLag(unpublished),
    partitionEndOffsets,
    topicMessages,
    consumerGroups,
    consumerLagTotal,
  };
}
