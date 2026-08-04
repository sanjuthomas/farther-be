import type { Db } from "../db.js";
import type {
  DlqEntry,
  DlqListSnapshot,
  DlqStatus,
  DlqVersionSummary,
} from "../../shared/types.js";

export type { DlqEntry };

/** Sentinel matching portfolio / ETL live `"out"`. */
export const DLQ_CURRENT_OUT = new Date("9999-12-31T23:59:59.000Z");

const EMPTY_BY_STATUS: Record<DlqStatus, number> = {
  NEW: 0,
  REPAIRED: 0,
  RESUBMITTED: 0,
  PROCESSED: 0,
  ERRORED: 0,
};

export type DlqRow = {
  id: string | number;
  dlq_id: string | number;
  version_number: number;
  status: DlqStatus;
  recorded_at: Date;
  client_id: string | null;
  event_id: string | null;
  webhook_event_id: string | number | null;
  zip_file_name: string | null;
  file_name: string | null;
  absolute_path: string | null;
  payload: string | null;
  error_code: string;
  detail: string;
  attempt_count: number;
  resubmit_event_id: string | null;
  related_dlq_id: string | number | null;
  mutated_by: string | null;
  in: Date;
  out: Date;
};

export function mapEntry(row: DlqRow): DlqEntry {
  return {
    id: Number(row.id),
    dlqId: Number(row.dlq_id),
    versionNumber: Number(row.version_number),
    status: row.status,
    recordedAt: row.recorded_at.toISOString(),
    clientId: row.client_id,
    eventId: row.event_id,
    webhookEventId: row.webhook_event_id == null ? null : Number(row.webhook_event_id),
    zipFileName: row.zip_file_name,
    fileName: row.file_name,
    absolutePath: row.absolute_path,
    payload: row.payload,
    errorCode: row.error_code,
    detail: row.detail,
    attemptCount: Number(row.attempt_count),
    resubmitEventId: row.resubmit_event_id ?? null,
    relatedDlqId: row.related_dlq_id == null ? null : Number(row.related_dlq_id),
    mutatedBy: row.mutated_by ?? null,
    inAt: row.in.toISOString(),
    outAt: row.out.toISOString(),
  };
}

export const SELECT_COLS = `
  id, dlq_id, version_number, status::text AS status, recorded_at, client_id, event_id,
  webhook_event_id, zip_file_name, file_name, absolute_path, payload, error_code, detail,
  attempt_count, resubmit_event_id, related_dlq_id, mutated_by,
  "in", "out"
`;

export async function fetchDlqList(db: Db, limit = 200): Promise<DlqListSnapshot> {
  const [counts, byStatusRows, byCode, recent] = await Promise.all([
    db.query<{ total: string; last1h: string; last24h: string }>(
      `
      SELECT
        COUNT(*)::text AS total,
        COUNT(*) FILTER (WHERE "in" >= NOW() - INTERVAL '1 hour')::text AS last1h,
        COUNT(*) FILTER (WHERE "in" >= NOW() - INTERVAL '24 hours')::text AS last24h
      FROM ops.feed_dlq
      WHERE "out" = $1
      `,
      [DLQ_CURRENT_OUT],
    ),
    db.query<{ status: DlqStatus; count: string }>(
      `
      SELECT status::text AS status, COUNT(*)::text AS count
      FROM ops.feed_dlq
      WHERE "out" = $1
      GROUP BY status
      `,
      [DLQ_CURRENT_OUT],
    ),
    db.query<{ error_code: string; count: string }>(
      `
      SELECT error_code, COUNT(*)::text AS count
      FROM ops.feed_dlq
      WHERE "out" = $1
      GROUP BY error_code
      ORDER BY COUNT(*) DESC, error_code
      `,
      [DLQ_CURRENT_OUT],
    ),
    db.query<DlqRow>(
      `
      SELECT ${SELECT_COLS}
      FROM ops.feed_dlq
      WHERE "out" = $1
      ORDER BY
        CASE status::text
          WHEN 'REPAIRED' THEN 0
          WHEN 'RESUBMITTED' THEN 1
          WHEN 'ERRORED' THEN 2
          WHEN 'NEW' THEN 3
          ELSE 4
        END,
        "in" DESC,
        dlq_id DESC
      LIMIT $2
      `,
      [DLQ_CURRENT_OUT, limit],
    ),
  ]);

  const c = counts.rows[0] ?? { total: "0", last1h: "0", last24h: "0" };
  const byStatus: Record<DlqStatus, number> = { ...EMPTY_BY_STATUS };
  for (const row of byStatusRows.rows) {
    if (row.status in byStatus) {
      byStatus[row.status] = Number(row.count);
    }
  }
  const byErrorCode: Record<string, number> = {};
  for (const row of byCode.rows) {
    byErrorCode[row.error_code] = Number(row.count);
  }

  return {
    total: Number(c.total),
    last1h: Number(c.last1h),
    last24h: Number(c.last24h),
    byStatus,
    byErrorCode,
    entries: recent.rows.map(mapEntry),
  };
}

export async function fetchLiveDlqEntry(db: Db, dlqId: number): Promise<DlqEntry | null> {
  const result = await db.query<DlqRow>(
    `
    SELECT ${SELECT_COLS}
    FROM ops.feed_dlq
    WHERE dlq_id = $1 AND "out" = $2
    `,
    [dlqId, DLQ_CURRENT_OUT],
  );
  const row = result.rows[0];
  return row ? mapEntry(row) : null;
}

export async function fetchLiveDlqEntries(db: Db, dlqIds: number[]): Promise<DlqEntry[]> {
  if (dlqIds.length === 0) return [];
  const result = await db.query<DlqRow>(
    `
    SELECT ${SELECT_COLS}
    FROM ops.feed_dlq
    WHERE dlq_id = ANY($1::bigint[]) AND "out" = $2
    `,
    [dlqIds, DLQ_CURRENT_OUT],
  );
  return result.rows.map(mapEntry);
}

export async function fetchLiveResubmitted(db: Db): Promise<DlqEntry[]> {
  const result = await db.query<DlqRow>(
    `
    SELECT ${SELECT_COLS}
    FROM ops.feed_dlq
    WHERE "out" = $1 AND status = 'RESUBMITTED'::ops.feed_dlq_status
    ORDER BY "in" ASC
    `,
    [DLQ_CURRENT_OUT],
  );
  return result.rows.map(mapEntry);
}

export async function fetchDlqVersionHistory(db: Db, dlqId: number): Promise<DlqVersionSummary[]> {
  const result = await db.query<{
    version_number: number;
    status: DlqStatus;
    in: Date;
    out: Date;
    error_code: string;
    related_dlq_id: string | number | null;
    mutated_by: string | null;
    live: boolean;
  }>(
    `
    SELECT version_number, status::text AS status, "in", "out", error_code, related_dlq_id,
           mutated_by, ("out" = $2) AS live
    FROM ops.feed_dlq
    WHERE dlq_id = $1
    ORDER BY version_number DESC
    `,
    [dlqId, DLQ_CURRENT_OUT],
  );
  return result.rows.map((row) => ({
    versionNumber: Number(row.version_number),
    status: row.status,
    inAt: row.in.toISOString(),
    outAt: row.out.toISOString(),
    errorCode: row.error_code,
    relatedDlqId: row.related_dlq_id == null ? null : Number(row.related_dlq_id),
    mutatedBy: row.mutated_by ?? null,
    live: Boolean(row.live),
  }));
}

type AdvancePatch = {
  status: DlqStatus;
  payload?: string;
  eventId?: string | null;
  zipFileName?: string | null;
  fileName?: string | null;
  absolutePath?: string | null;
  resubmitEventId?: string | null;
  relatedDlqId?: number | null;
  mutatedBy?: string | null;
};

async function advanceLiveVersion(
  db: Db,
  dlqId: number,
  expectedStatuses: DlqStatus[],
  patch: AdvancePatch,
): Promise<DlqEntry> {
  const client = await db.connect();
  try {
    await client.query("BEGIN");
    const live = await client.query<DlqRow>(
      `
      SELECT ${SELECT_COLS}
      FROM ops.feed_dlq
      WHERE dlq_id = $1 AND "out" = $2
      FOR UPDATE
      `,
      [dlqId, DLQ_CURRENT_OUT],
    );
    const current = live.rows[0];
    if (!current) {
      await client.query("ROLLBACK");
      throw new DlqNotFoundError(dlqId);
    }
    if (!expectedStatuses.includes(current.status)) {
      await client.query("ROLLBACK");
      throw new DlqInvalidStateError(
        dlqId,
        current.status,
        `expected ${expectedStatuses.join("|")}`,
      );
    }

    const nowResult = await client.query<{ now: Date }>("SELECT NOW() AS now");
    const now = nowResult.rows[0].now;
    const close = await client.query(
      `
      UPDATE ops.feed_dlq
      SET "out" = $1
      WHERE dlq_id = $2 AND version_number = $3 AND "out" = $4
      `,
      [now, dlqId, current.version_number, DLQ_CURRENT_OUT],
    );
    if (close.rowCount !== 1) {
      await client.query("ROLLBACK");
      throw new DlqConflictError(dlqId);
    }

    const nextVersion = Number(current.version_number) + 1;
    const mutatedBy =
      patch.mutatedBy !== undefined ? patch.mutatedBy : (current.mutated_by ?? null);
    const inserted = await client.query<DlqRow>(
      `
      INSERT INTO ops.feed_dlq
        (dlq_id, version_number, status, recorded_at, client_id, event_id, webhook_event_id,
         zip_file_name, file_name, absolute_path, payload, error_code, detail,
         attempt_count, resubmit_event_id, related_dlq_id, mutated_by, "in", "out")
      VALUES
        ($1, $2, $3::ops.feed_dlq_status, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13,
         $14, $15, $16, $17, $18, $19)
      RETURNING ${SELECT_COLS}
      `,
      [
        dlqId,
        nextVersion,
        patch.status,
        now,
        current.client_id,
        patch.eventId !== undefined ? patch.eventId : current.event_id,
        current.webhook_event_id,
        patch.zipFileName !== undefined ? patch.zipFileName : current.zip_file_name,
        patch.fileName !== undefined ? patch.fileName : current.file_name,
        patch.absolutePath !== undefined ? patch.absolutePath : current.absolute_path,
        patch.payload !== undefined ? patch.payload : current.payload,
        current.error_code,
        current.detail,
        current.attempt_count,
        patch.resubmitEventId !== undefined ? patch.resubmitEventId : current.resubmit_event_id,
        patch.relatedDlqId !== undefined ? patch.relatedDlqId : current.related_dlq_id,
        mutatedBy,
        now,
        DLQ_CURRENT_OUT,
      ],
    );
    await client.query("COMMIT");
    return mapEntry(inserted.rows[0]);
  } catch (err) {
    try {
      await client.query("ROLLBACK");
    } catch {
      /* ignore */
    }
    throw err;
  } finally {
    client.release();
  }
}

/**
 * Close the live DLQ version and insert the next version with a repaired payload
 * and status {@code REPAIRED}.
 */
export async function saveRepairedDlqPayload(
  db: Db,
  dlqId: number,
  payload: string,
  mutatedBy: string,
): Promise<DlqEntry> {
  return advanceLiveVersion(db, dlqId, ["NEW", "REPAIRED", "ERRORED"], {
    status: "REPAIRED",
    payload,
    relatedDlqId: null,
    resubmitEventId: null,
    mutatedBy,
  });
}

export async function markDlqResubmitted(
  db: Db,
  dlqId: number,
  opts: {
    eventId: string;
    zipFileName: string;
    fileName: string;
    absolutePath: string;
    mutatedBy: string;
  },
): Promise<DlqEntry> {
  return advanceLiveVersion(db, dlqId, ["REPAIRED"], {
    status: "RESUBMITTED",
    eventId: opts.eventId,
    zipFileName: opts.zipFileName,
    fileName: opts.fileName,
    absolutePath: opts.absolutePath,
    resubmitEventId: opts.eventId,
    relatedDlqId: null,
    mutatedBy: opts.mutatedBy,
  });
}

export async function markDlqProcessed(
  db: Db,
  dlqId: number,
  mutatedBy = "system:resubmit-monitor",
): Promise<DlqEntry> {
  return advanceLiveVersion(db, dlqId, ["RESUBMITTED"], {
    status: "PROCESSED",
    mutatedBy,
  });
}

/** Mark live DLQ PROCESSED after ops requeues the related outbox row (transient exhaust). */
export async function markDlqProcessedAfterRequeue(
  db: Db,
  dlqId: number,
  mutatedBy: string,
): Promise<DlqEntry> {
  return advanceLiveVersion(db, dlqId, ["NEW", "ERRORED"], {
    status: "PROCESSED",
    mutatedBy,
  });
}

export async function markDlqErrored(
  db: Db,
  dlqId: number,
  relatedDlqId: number | null,
  mutatedBy = "system:resubmit-monitor",
): Promise<DlqEntry> {
  return advanceLiveVersion(db, dlqId, ["RESUBMITTED"], {
    status: "ERRORED",
    relatedDlqId,
    mutatedBy,
  });
}

export async function findNewDlqForResubmit(
  db: Db,
  opts: { resubmitEventId: string; clientId: string; excludeDlqId: number },
): Promise<number | null> {
  const result = await db.query<{ dlq_id: string | number }>(
    `
    SELECT dlq_id
    FROM ops.feed_dlq
    WHERE event_id = $1
      AND client_id = $2
      AND dlq_id <> $3
      AND "out" = $4
      AND status = 'NEW'::ops.feed_dlq_status
    ORDER BY id DESC
    LIMIT 1
    `,
    [opts.resubmitEventId, opts.clientId, opts.excludeDlqId, DLQ_CURRENT_OUT],
  );
  const row = result.rows[0];
  return row ? Number(row.dlq_id) : null;
}

export async function fetchWebhookStatus(db: Db, eventId: string): Promise<string | null> {
  const result = await db.query<{ status: string }>(
    `
    SELECT status::text AS status
    FROM ops.webhook_event
    WHERE event_id = $1
    `,
    [eventId],
  );
  return result.rows[0]?.status ?? null;
}

export async function portfolioClientLoadedSince(
  portfolioDb: Db,
  clientId: string,
  since: Date,
): Promise<boolean> {
  // Account is day-scoped (has "in", no "out"). A post-resubmit load always appends
  // at least one account version; client SCD2 may skip if attributes are unchanged.
  const result = await portfolioDb.query<{ ok: boolean }>(
    `
    SELECT EXISTS (
      SELECT 1
      FROM portfolio.account
      WHERE client_id = $1
        AND "in" >= $2
    ) AS ok
    `,
    [clientId, since],
  );
  return Boolean(result.rows[0]?.ok);
}

export class DlqNotFoundError extends Error {
  constructor(readonly dlqId: number) {
    super(`DLQ case ${dlqId} not found (or not live)`);
    this.name = "DlqNotFoundError";
  }
}

export class DlqConflictError extends Error {
  constructor(readonly dlqId: number) {
    super(`DLQ case ${dlqId} was modified concurrently; refresh and retry`);
    this.name = "DlqConflictError";
  }
}

export class DlqInvalidStateError extends Error {
  constructor(
    readonly dlqId: number,
    readonly status: DlqStatus,
    detail: string,
  ) {
    super(`DLQ case ${dlqId} is ${status}; ${detail}`);
    this.name = "DlqInvalidStateError";
  }
}
