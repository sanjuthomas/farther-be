/** JDBC publish lag: feed_file rows ahead of the connector's incrementing offset. */
export function computePublishLag(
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
