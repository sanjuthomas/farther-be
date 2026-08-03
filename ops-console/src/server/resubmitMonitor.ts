import type { Db } from "./db.js";
import {
  fetchLiveResubmitted,
  fetchWebhookStatus,
  findNewDlqForResubmit,
  markDlqErrored,
  markDlqProcessed,
  portfolioClientLoadedSince,
  type DlqEntry,
} from "./metrics/dlq.js";

function resolveClientIdSafe(entry: DlqEntry): string | null {
  if (entry.clientId?.trim()) return entry.clientId.trim();
  if (entry.fileName?.toLowerCase().endsWith(".json")) {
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
  return null;
}

async function tick(opsDb: Db, portfolioDb: Db): Promise<void> {
  const pending = await fetchLiveResubmitted(opsDb);
  for (const entry of pending) {
    const eventId = entry.resubmitEventId ?? entry.eventId;
    if (!eventId) {
      continue;
    }
    const clientId = resolveClientIdSafe(entry);
    if (!clientId) {
      continue;
    }

    try {
      const webhookStatus = await fetchWebhookStatus(opsDb, eventId);
      if (webhookStatus === "FAILED") {
        await markDlqErrored(opsDb, entry.dlqId, null);
        console.log(`dlq ${entry.dlqId} → ERRORED (webhook FAILED event_id=${eventId})`);
        continue;
      }

      const related = await findNewDlqForResubmit(opsDb, {
        resubmitEventId: eventId,
        clientId,
        excludeDlqId: entry.dlqId,
      });
      if (related != null) {
        await markDlqErrored(opsDb, entry.dlqId, related);
        console.log(`dlq ${entry.dlqId} → ERRORED (related dlq ${related})`);
        continue;
      }

      const since = new Date(entry.inAt);
      if (await portfolioClientLoadedSince(portfolioDb, clientId, since)) {
        await markDlqProcessed(opsDb, entry.dlqId);
        console.log(`dlq ${entry.dlqId} → PROCESSED (client ${clientId})`);
      }
    } catch (err) {
      console.error(`resubmit monitor failed for dlq ${entry.dlqId}:`, err);
    }
  }
}

export function startResubmitMonitor(opts: {
  opsDb: Db;
  portfolioDb: Db;
  intervalMs: number;
}): { stop: () => void } {
  let stopped = false;
  const run = async () => {
    if (stopped) return;
    try {
      await tick(opts.opsDb, opts.portfolioDb);
    } catch (err) {
      console.error("resubmit monitor tick failed:", err);
    }
  };
  void run();
  const id = setInterval(() => void run(), opts.intervalMs);
  return {
    stop: () => {
      stopped = true;
      clearInterval(id);
    },
  };
}
