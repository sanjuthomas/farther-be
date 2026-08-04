/** Unprocessed outbox rows waiting for ETL to claim and load. */
export function computeOutboxLag(unprocessedCount: number): number {
  return Math.max(0, unprocessedCount);
}

export function ageSeconds(from: Date | null, now: Date): number | null {
  if (from === null) {
    return null;
  }
  return Math.max(0, Math.floor((now.getTime() - from.getTime()) / 1000));
}
