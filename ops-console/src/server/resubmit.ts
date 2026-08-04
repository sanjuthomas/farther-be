import type { Db } from "./db.js";
import { postFeedArrived } from "./ingest.js";
import {
  DlqInvalidStateError,
  DlqNotFoundError,
  fetchLiveDlqEntries,
  markDlqResubmitted,
  type DlqEntry,
} from "./metrics/dlq.js";
import { writeLandingZip } from "./zip.js";

export class ResubmitValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ResubmitValidationError";
  }
}

export class ResubmitIngestError extends Error {
  constructor(
    readonly status: number,
    readonly body: unknown,
  ) {
    super(`ingest-api rejected resubmit webhook (${status})`);
    this.name = "ResubmitIngestError";
  }
}

export function resolveClientId(entry: {
  clientId: string | null;
  fileName: string | null;
  payload: string | null;
}): string {
  if (entry.clientId && entry.clientId.trim()) {
    return entry.clientId.trim();
  }
  if (entry.fileName && entry.fileName.toLowerCase().endsWith(".json")) {
    return entry.fileName.slice(0, -5);
  }
  if (entry.payload) {
    try {
      const parsed = JSON.parse(entry.payload) as { client_id?: unknown };
      if (typeof parsed.client_id === "string" && parsed.client_id.trim()) {
        return parsed.client_id.trim();
      }
    } catch {
      /* ignore */
    }
  }
  throw new ResubmitValidationError(
    `Cannot resolve client_id for DLQ entry (file=${entry.fileName ?? "—"})`,
  );
}

export type ResubmitResult = {
  eventId: string;
  zipFileName: string;
  absolutePath: string;
  entries: DlqEntry[];
};

export async function resubmitRepairedDlqs(opts: {
  db: Db;
  landingDir: string;
  ingestApiBaseUrl: string;
  accessToken: string | null;
  dlqIds: number[];
  mutatedBy: string;
}): Promise<ResubmitResult> {
  const uniqueIds = [...new Set(opts.dlqIds)];
  if (uniqueIds.length === 0) {
    throw new ResubmitValidationError("dlqIds must not be empty");
  }

  const live = await fetchLiveDlqEntries(opts.db, uniqueIds);
  if (live.length !== uniqueIds.length) {
    const found = new Set(live.map((e) => e.dlqId));
    const missing = uniqueIds.filter((id) => !found.has(id));
    throw new DlqNotFoundError(missing[0]!);
  }

  for (const entry of live) {
    if (entry.status !== "REPAIRED") {
      throw new DlqInvalidStateError(entry.dlqId, entry.status, "expected REPAIRED");
    }
    if (!entry.payload?.trim()) {
      throw new ResubmitValidationError(`DLQ ${entry.dlqId} has empty payload`);
    }
  }

  const byClient = new Map<string, DlqEntry>();
  for (const entry of live) {
    const clientId = resolveClientId(entry);
    if (byClient.has(clientId)) {
      throw new ResubmitValidationError(
        `Duplicate client_id ${clientId} in selection (DLQ ${byClient.get(clientId)!.dlqId} and ${entry.dlqId})`,
      );
    }
    byClient.set(clientId, entry);
  }

  const zipFiles = [...byClient.entries()].map(([clientId, entry]) => ({
    name: `${clientId}.json`,
    data: Buffer.from(entry.payload!, "utf8"),
  }));

  const landed = await writeLandingZip(opts.landingDir, zipFiles);
  const ingest = await postFeedArrived({
    ingestApiBaseUrl: opts.ingestApiBaseUrl,
    accessToken: opts.accessToken,
    absolutePath: landed.absolutePath,
    checksum: landed.checksum,
    eventId: landed.eventId,
  });
  if (!ingest.ok) {
    throw new ResubmitIngestError(ingest.status, ingest.body);
  }

  const updated: DlqEntry[] = [];
  for (const [clientId, entry] of byClient) {
    updated.push(
      await markDlqResubmitted(opts.db, entry.dlqId, {
        eventId: landed.eventId,
        zipFileName: landed.zipFileName,
        fileName: `${clientId}.json`,
        absolutePath: landed.absolutePath,
        mutatedBy: opts.mutatedBy,
      }),
    );
  }

  return {
    eventId: landed.eventId,
    zipFileName: landed.zipFileName,
    absolutePath: landed.absolutePath,
    entries: updated,
  };
}
