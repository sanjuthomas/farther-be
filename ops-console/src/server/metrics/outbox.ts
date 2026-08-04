import type { OutboxSnapshot, OutboxSkipRow } from "../../shared/types.js";
import type { Db } from "../db.js";
import { computeOutboxLag } from "./lag.js";

export async function fetchOutboxSnapshot(db: Db): Promise<OutboxSnapshot> {
  const [feedRes, skipCountRes, recentSkipRes] = await Promise.all([
    db.query<{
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
    ),
    db.query<{ count: string }>(
      `SELECT COUNT(*)::text AS count
         FROM ops.feed_file
        WHERE terminal_outcome = 'duplicate_payload'
          AND processed_at >= NOW() - INTERVAL '24 hours'`,
    ),
    db.query<{
      id: string;
      client_id: string;
      file_name: string;
      payload_checksum: string | null;
      processed_at: Date;
    }>(
      `SELECT id::text,
              client_id,
              file_name,
              payload_checksum,
              processed_at
         FROM ops.feed_file
        WHERE terminal_outcome = 'duplicate_payload'
          AND processed_at >= NOW() - INTERVAL '24 hours'
        ORDER BY processed_at DESC
        LIMIT 10`,
    ),
  ]);

  const maxFeedFileId = Number(feedRes.rows[0]?.max_id ?? 0);
  const feedFileTotal = Number(feedRes.rows[0]?.total ?? 0);
  const unprocessed = Number(feedRes.rows[0]?.unprocessed ?? 0);
  const claimedCount = Number(feedRes.rows[0]?.claimed ?? 0);
  const duplicatePayloadLast24h = Number(skipCountRes.rows[0]?.count ?? 0);
  const recentDuplicatePayload: OutboxSkipRow[] = recentSkipRes.rows.map((row) => ({
    id: Number(row.id),
    clientId: row.client_id,
    fileName: row.file_name,
    payloadChecksum: row.payload_checksum,
    processedAt: row.processed_at.toISOString(),
  }));

  return {
    maxFeedFileId,
    feedFileTotal,
    unprocessedCount: unprocessed,
    claimedCount,
    outboxLag: computeOutboxLag(unprocessed),
    duplicatePayloadLast24h,
    recentDuplicatePayload,
  };
}
