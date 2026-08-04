import type { Db } from "../db.js";
import {
  DlqInvalidStateError,
  DlqNotFoundError,
  fetchLiveDlqEntry,
  markDlqProcessedAfterRequeue,
  type DlqEntry,
} from "./dlq.js";

export class OutboxRequeueError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "OutboxRequeueError";
  }
}

/**
 * Reset a processed feed_file row back to the unprocessed outbox (clear claim + attempt budget).
 * Used after TRANSIENT_EXHAUSTED so ops can retry once infra recovers.
 */
export async function requeueFeedFileByAbsolutePath(db: Db, absolutePath: string): Promise<number> {
  const result = await db.query<{ id: string | number }>(
    `
    UPDATE ops.feed_file
    SET processed_at = NULL,
        process_owner = NULL,
        process_claimed_at = NULL,
        attempt_count = 0,
        last_error = NULL,
        terminal_outcome = NULL,
        payload_checksum = NULL
    WHERE absolute_path = $1
      AND processed_at IS NOT NULL
    RETURNING id
    `,
    [absolutePath],
  );
  const row = result.rows[0];
  if (!row) {
    throw new OutboxRequeueError(`No processed feed_file found for absolute_path=${absolutePath}`);
  }
  return Number(row.id);
}

/**
 * Requeue the outbox row for a TRANSIENT_EXHAUSTED DLQ case and mark the DLQ PROCESSED.
 */
export async function requeueOutboxFromTransientDlq(
  db: Db,
  dlqId: number,
  mutatedBy: string,
): Promise<{ feedFileId: number; entry: DlqEntry }> {
  const live = await fetchLiveDlqEntry(db, dlqId);
  if (!live) {
    throw new DlqNotFoundError(dlqId);
  }
  if (live.errorCode !== "TRANSIENT_EXHAUSTED") {
    throw new DlqInvalidStateError(
      dlqId,
      live.status,
      `requeue requires error_code TRANSIENT_EXHAUSTED (got ${live.errorCode})`,
    );
  }
  if (live.status !== "NEW" && live.status !== "ERRORED") {
    throw new DlqInvalidStateError(dlqId, live.status, "requeue expects NEW or ERRORED");
  }
  if (!live.absolutePath?.trim()) {
    throw new OutboxRequeueError(`DLQ ${dlqId} has no absolute_path to requeue`);
  }

  const feedFileId = await requeueFeedFileByAbsolutePath(db, live.absolutePath.trim());
  const entry = await markDlqProcessedAfterRequeue(db, dlqId, mutatedBy);
  return { feedFileId, entry };
}
