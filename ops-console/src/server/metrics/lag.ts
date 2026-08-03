/** Unpublished outbox rows waiting for stager to produce to Kafka. */
export function computePublishLag(unpublishedCount: number): number {
  return Math.max(0, unpublishedCount);
}

export function computePartitionLag(endOffset: bigint, committedOffset: bigint | null): number {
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
