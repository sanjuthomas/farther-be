import type { OutboxSnapshot } from "../../shared/types.js";
import type { Db } from "../db.js";
import { computeOutboxLag } from "./lag.js";

export async function fetchOutboxSnapshot(db: Db): Promise<OutboxSnapshot> {
  const feedRes = await db.query<{
    max_id: string | null;
    total: string;
    unprocessed: string;
    claimed: string;
  }>(
    `SELECT MAX(id)::text AS max_id,
            COUNT(*)::text AS total,
            COUNT(*) FILTER (WHERE processed_at IS NULL)::text AS unprocessed,
            COUNT(*) FILTER (
              WHERE processed_at IS NULL AND process_owner IS NOT NULL
            )::text AS claimed
       FROM ops.feed_file`,
  );

  const maxFeedFileId = Number(feedRes.rows[0]?.max_id ?? 0);
  const feedFileTotal = Number(feedRes.rows[0]?.total ?? 0);
  const unprocessed = Number(feedRes.rows[0]?.unprocessed ?? 0);
  const claimedCount = Number(feedRes.rows[0]?.claimed ?? 0);

  return {
    maxFeedFileId,
    feedFileTotal,
    unprocessedCount: unprocessed,
    claimedCount,
    outboxLag: computeOutboxLag(unprocessed),
  };
}
