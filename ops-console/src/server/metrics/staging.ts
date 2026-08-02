import type { StagingFile, StagingSnapshot } from "../../shared/types.js";
import type { Db } from "../db.js";

type FileRow = {
  id: string;
  event_id: string;
  zip_file_name: string;
  file_name: string;
  client_id: string;
  absolute_path: string;
  recorded_at: Date;
};

export async function fetchStagingSnapshot(db: Db): Promise<StagingSnapshot> {
  const [totalsRes, processingRes, recentRes] = await Promise.all([
    db.query<{
      total: string;
      last1h: string;
      last24h: string;
      zips: string;
    }>(
      `SELECT
         COUNT(*)::text AS total,
         COUNT(*) FILTER (WHERE recorded_at >= NOW() - INTERVAL '1 hour')::text AS last1h,
         COUNT(*) FILTER (WHERE recorded_at >= NOW() - INTERVAL '24 hours')::text AS last24h,
         COUNT(DISTINCT zip_file_name)::text AS zips
       FROM ops.feed_file`,
    ),
    db.query<{ count: string }>(
      `SELECT COUNT(*)::text AS count
       FROM ops.webhook_event
       WHERE status = 'PROCESSING'`,
    ),
    db.query<FileRow>(
      `SELECT id, event_id, zip_file_name, file_name, client_id, absolute_path, recorded_at
       FROM ops.feed_file
       ORDER BY recorded_at DESC
       LIMIT 20`,
    ),
  ]);

  const totals = totalsRes.rows[0];
  const recent: StagingFile[] = recentRes.rows.map((row) => ({
    id: Number(row.id),
    eventId: row.event_id,
    zipFileName: row.zip_file_name,
    fileName: row.file_name,
    clientId: row.client_id,
    absolutePath: row.absolute_path,
    recordedAt: row.recorded_at.toISOString(),
  }));

  return {
    feedFileTotal: Number(totals?.total ?? 0),
    feedFileLast1h: Number(totals?.last1h ?? 0),
    feedFileLast24h: Number(totals?.last24h ?? 0),
    distinctZips: Number(totals?.zips ?? 0),
    processingClaims: Number(processingRes.rows[0]?.count ?? 0),
    recent,
  };
}
