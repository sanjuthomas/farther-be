export type FeedArrivedResult = {
  ok: boolean;
  status: number;
  body: unknown;
};

/**
 * POST the same webhook shape harness uses. Caller supplies a user JWT with realm role admin.
 */
export async function postFeedArrived(opts: {
  ingestApiBaseUrl: string;
  accessToken: string | null;
  absolutePath: string;
  checksum: string;
  eventId: string;
  source?: string;
}): Promise<FeedArrivedResult> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (opts.accessToken) {
    headers.Authorization = `Bearer ${opts.accessToken}`;
  }
  const payload = {
    event_id: opts.eventId,
    event_type: "feed.arrived",
    occurred_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    source: opts.source ?? "ops-console",
    feed: {
      absolute_path: opts.absolutePath,
      checksum: opts.checksum,
      checksum_algorithm: "SHA-256",
    },
  };
  const url = `${opts.ingestApiBaseUrl.replace(/\/$/, "")}/webhooks/v1/feeds/client-portfolio`;
  const res = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
  });
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  return { ok: res.ok, status: res.status, body };
}
