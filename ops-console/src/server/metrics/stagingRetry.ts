import type { Db } from "../db.js";
import {
  DlqInvalidStateError,
  DlqNotFoundError,
  fetchLiveDlqEntry,
  markDlqProcessedAfterRequeue,
  type DlqEntry,
} from "./dlq.js";

export class StagingRetryError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StagingRetryError";
  }
}

/**
 * Reset a FAILED webhook_event back to ACCEPTED (fresh unzip attempt budget).
 * Used after STAGING_FAILED so ops can retry once the landing zip is fixed or infra recovers.
 */
export async function resetFailedWebhookToAccepted(
  db: Db,
  webhookEventId: number,
): Promise<number> {
  const result = await db.query<{ id: string | number }>(
    `
    UPDATE ops.webhook_event
    SET status = 'ACCEPTED'::ops.webhook_event_status,
        owner = NULL,
        claimed_at = NULL,
        processed_at = NULL,
        failed_at = NULL,
        attempt_count = 0,
        last_error = NULL
    WHERE id = $1
      AND status = 'FAILED'::ops.webhook_event_status
    RETURNING id
    `,
    [webhookEventId],
  );
  const row = result.rows[0];
  if (!row) {
    throw new StagingRetryError(
      `No FAILED webhook_event found for id=${webhookEventId} (already retried or not terminal)`,
    );
  }
  return Number(row.id);
}

/**
 * Reset the FAILED webhook for a STAGING_FAILED DLQ case and mark the DLQ PROCESSED.
 */
export async function retryStagingFromFailedDlq(
  db: Db,
  dlqId: number,
  mutatedBy: string,
): Promise<{ webhookEventId: number; entry: DlqEntry }> {
  const live = await fetchLiveDlqEntry(db, dlqId);
  if (!live) {
    throw new DlqNotFoundError(dlqId);
  }
  if (live.errorCode !== "STAGING_FAILED") {
    throw new DlqInvalidStateError(
      dlqId,
      live.status,
      `retry-staging requires error_code STAGING_FAILED (got ${live.errorCode})`,
    );
  }
  if (live.status !== "NEW" && live.status !== "ERRORED") {
    throw new DlqInvalidStateError(dlqId, live.status, "retry-staging expects NEW or ERRORED");
  }
  if (live.webhookEventId == null) {
    throw new StagingRetryError(`DLQ ${dlqId} has no webhook_event_id to reset`);
  }

  const webhookEventId = await resetFailedWebhookToAccepted(db, live.webhookEventId);
  const entry = await markDlqProcessedAfterRequeue(db, dlqId, mutatedBy);
  return { webhookEventId, entry };
}
