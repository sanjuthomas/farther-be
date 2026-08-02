import type {
  ArrivalEvent,
  ArrivalFailedEvent,
  ArrivalSnapshot,
  WebhookStatus,
} from "../../shared/types.js";
import type { Db } from "../db.js";
import { ageSeconds } from "./lag.js";

type StatusRow = { status: WebhookStatus; count: string };
type AgeRow = { recorded_at: Date | null; claimed_at: Date | null };
type EventRow = {
  id: string;
  event_id: string;
  status: WebhookStatus;
  source: string;
  absolute_path: string;
  owner: string | null;
  claimed_at: Date | null;
  recorded_at: Date;
  attempt_count: number;
  last_error: string | null;
};
type FailedRow = {
  id: string;
  event_id: string;
  absolute_path: string;
  attempt_count: number;
  last_error: string | null;
  failed_at: Date | null;
  recorded_at: Date;
};

const EMPTY_STATUS: Record<WebhookStatus, number> = {
  ACCEPTED: 0,
  PROCESSING: 0,
  PROCESSED: 0,
  FAILED: 0,
};

export async function fetchArrivalSnapshot(
  db: Db,
  now: Date = new Date(),
): Promise<ArrivalSnapshot> {
  const [statusRes, countsRes, oldestAcceptedRes, oldestProcessingRes, recentRes, failedRes] =
    await Promise.all([
      db.query<StatusRow>(
        `SELECT status, COUNT(*)::text AS count
         FROM ops.webhook_event
         GROUP BY status`,
      ),
      db.query<{ last1h: string; last24h: string }>(
        `SELECT
           COUNT(*) FILTER (WHERE recorded_at >= NOW() - INTERVAL '1 hour')::text AS last1h,
           COUNT(*) FILTER (WHERE recorded_at >= NOW() - INTERVAL '24 hours')::text AS last24h
         FROM ops.webhook_event`,
      ),
      db.query<AgeRow>(
        `SELECT recorded_at, NULL::timestamptz AS claimed_at
         FROM ops.webhook_event
         WHERE status = 'ACCEPTED'
         ORDER BY recorded_at ASC
         LIMIT 1`,
      ),
      db.query<AgeRow>(
        `SELECT claimed_at, recorded_at
         FROM ops.webhook_event
         WHERE status = 'PROCESSING'
         ORDER BY claimed_at ASC NULLS LAST
         LIMIT 1`,
      ),
      db.query<EventRow>(
        `SELECT id, event_id, status, source, absolute_path, owner, claimed_at, recorded_at,
                attempt_count, last_error
         FROM ops.webhook_event
         ORDER BY recorded_at DESC
         LIMIT 20`,
      ),
      db.query<FailedRow>(
        `SELECT id, event_id, absolute_path, attempt_count, last_error, failed_at, recorded_at
         FROM ops.webhook_event
         WHERE status = 'FAILED'
         ORDER BY failed_at DESC NULLS LAST, recorded_at DESC
         LIMIT 20`,
      ),
    ]);

  const byStatus = { ...EMPTY_STATUS };
  for (const row of statusRes.rows) {
    byStatus[row.status] = Number(row.count);
  }
  const total =
    byStatus.ACCEPTED + byStatus.PROCESSING + byStatus.PROCESSED + byStatus.FAILED;

  const oldestAccepted = oldestAcceptedRes.rows[0]?.recorded_at ?? null;
  const oldestProcessing =
    oldestProcessingRes.rows[0]?.claimed_at ??
    oldestProcessingRes.rows[0]?.recorded_at ??
    null;

  const recent: ArrivalEvent[] = recentRes.rows.map((row) => ({
    id: Number(row.id),
    eventId: row.event_id,
    status: row.status,
    source: row.source,
    absolutePath: row.absolute_path,
    owner: row.owner,
    claimedAt: row.claimed_at ? row.claimed_at.toISOString() : null,
    recordedAt: row.recorded_at.toISOString(),
    attemptCount: Number(row.attempt_count ?? 0),
    lastError: row.last_error,
  }));

  const failed: ArrivalFailedEvent[] = failedRes.rows.map((row) => ({
    id: Number(row.id),
    eventId: row.event_id,
    absolutePath: row.absolute_path,
    attemptCount: Number(row.attempt_count ?? 0),
    lastError: row.last_error,
    failedAt: row.failed_at ? row.failed_at.toISOString() : null,
    recordedAt: row.recorded_at.toISOString(),
  }));

  return {
    byStatus,
    total,
    last1h: Number(countsRes.rows[0]?.last1h ?? 0),
    last24h: Number(countsRes.rows[0]?.last24h ?? 0),
    oldestAcceptedAgeSeconds: ageSeconds(oldestAccepted, now),
    oldestProcessingAgeSeconds: ageSeconds(oldestProcessing, now),
    recent,
    failed,
  };
}
