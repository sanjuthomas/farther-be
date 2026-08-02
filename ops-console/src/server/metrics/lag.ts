/** Offset-store view: IDs ahead of the connector's last committed incrementing offset. */
export function computeOffsetPublishLag(
  maxFeedFileId: number,
  jdbcIncrementingOffset: number | null,
): number {
  if (maxFeedFileId <= 0) {
    return 0;
  }
  if (jdbcIncrementingOffset === null) {
    return maxFeedFileId;
  }
  return Math.max(0, maxFeedFileId - jdbcIncrementingOffset);
}

/**
 * Publish lag for the UI.
 *
 * JDBC Connect commits source offsets asynchronously after producing, so
 * `max(id) − jdbcOffset` can stay elevated (e.g. a whole stress burst) while
 * the topic already has the rows and consumer lag is 0. Take the minimum of
 * the offset-store lag and (feed_file rows − topic messages) so the panel
 * tracks what is actually still unpublished.
 */
export function computePublishLag(
  maxFeedFileId: number,
  jdbcIncrementingOffset: number | null,
  feedFileTotal: number,
  topicMessages: number,
): number {
  const offsetLag = computeOffsetPublishLag(maxFeedFileId, jdbcIncrementingOffset);
  const countLag = Math.max(0, feedFileTotal - topicMessages);
  return Math.min(offsetLag, countLag);
}

export function computePartitionLag(
  endOffset: bigint,
  committedOffset: bigint | null,
): number {
  if (committedOffset === null) {
    return Number(endOffset);
  }
  const lag = endOffset - committedOffset;
  return lag > 0n ? Number(lag) : 0;
}

export function ageSeconds(from: Date | null, now: Date): number | null {
  if (from === null) {
    return null;
  }
  return Math.max(0, Math.floor((now.getTime() - from.getTime()) / 1000));
}

export function sumTopicMessages(endOffsets: Array<{ endOffset: string }>): number {
  return endOffsets.reduce((sum, p) => sum + Number(p.endOffset), 0);
}
