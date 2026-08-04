import type { OverviewSnapshot, DlqListSnapshot } from "../shared/types";
import type { PublicConfig, Tokens } from "./auth";

function authHeaders(tokens: Tokens | null, authDisabled: boolean): HeadersInit {
  const headers: HeadersInit = {};
  if (!authDisabled) {
    if (!tokens?.accessToken) {
      throw new Error("not_authenticated");
    }
    headers.Authorization = `Bearer ${tokens.accessToken}`;
  }
  return headers;
}

async function throwIfBad(res: Response, label: string): Promise<void> {
  if (res.status === 401) {
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    let detail = `${label} ${res.status}`;
    try {
      const body = (await res.json()) as { message?: string; error?: string };
      if (body.message) {
        detail = body.message;
      } else if (body.error) {
        detail = body.error;
      }
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
}

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const res = await fetch("/api/config");
  if (!res.ok) {
    throw new Error(`config ${res.status}`);
  }
  return res.json() as Promise<PublicConfig>;
}

export async function fetchOverview(
  tokens: Tokens | null,
  authDisabled: boolean,
): Promise<OverviewSnapshot> {
  const headers = authHeaders(tokens, authDisabled);
  const res = await fetch("/api/overview", { headers });
  if (res.status === 401) {
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    throw new Error(`overview ${res.status}`);
  }
  return res.json() as Promise<OverviewSnapshot>;
}

export async function fetchDlqList(
  tokens: Tokens | null,
  authDisabled: boolean,
): Promise<DlqListSnapshot> {
  const headers = authHeaders(tokens, authDisabled);
  const res = await fetch("/api/dlq", { headers });
  await throwIfBad(res, "dlq");
  return res.json() as Promise<DlqListSnapshot>;
}

export async function fetchDlqDetail(
  tokens: Tokens | null,
  authDisabled: boolean,
  dlqId: number,
): Promise<import("../shared/types").DlqDetailSnapshot> {
  const headers = authHeaders(tokens, authDisabled);
  const res = await fetch(`/api/dlq/${dlqId}`, { headers });
  await throwIfBad(res, "dlq");
  return res.json();
}

export async function saveDlqPayload(
  tokens: Tokens | null,
  authDisabled: boolean,
  dlqId: number,
  payload: string,
): Promise<import("../shared/types").DlqDetailSnapshot> {
  const headers: HeadersInit = {
    ...authHeaders(tokens, authDisabled),
    "Content-Type": "application/json",
  };
  const res = await fetch(`/api/dlq/${dlqId}`, {
    method: "PUT",
    headers,
    body: JSON.stringify({ payload }),
  });
  await throwIfBad(res, "dlq save");
  return res.json();
}

export async function resubmitDlqs(
  tokens: Tokens | null,
  authDisabled: boolean,
  dlqIds: number[],
): Promise<import("../shared/types").DlqResubmitResult> {
  const headers: HeadersInit = {
    ...authHeaders(tokens, authDisabled),
    "Content-Type": "application/json",
  };
  const res = await fetch("/api/dlq/resubmit", {
    method: "POST",
    headers,
    body: JSON.stringify({ dlqIds }),
  });
  await throwIfBad(res, "dlq resubmit");
  return res.json();
}

export async function requeueDlqOutbox(
  tokens: Tokens | null,
  authDisabled: boolean,
  dlqId: number,
): Promise<{
  feedFileId: number;
  entry: import("../shared/types").DlqEntry;
  versions: import("../shared/types").DlqVersionSummary[];
}> {
  const headers = authHeaders(tokens, authDisabled);
  const res = await fetch(`/api/dlq/${dlqId}/requeue`, {
    method: "POST",
    headers,
  });
  await throwIfBad(res, "dlq requeue");
  return res.json();
}

export async function retryDlqStaging(
  tokens: Tokens | null,
  authDisabled: boolean,
  dlqId: number,
): Promise<{
  webhookEventId: number;
  entry: import("../shared/types").DlqEntry;
  versions: import("../shared/types").DlqVersionSummary[];
}> {
  const headers = authHeaders(tokens, authDisabled);
  const res = await fetch(`/api/dlq/${dlqId}/retry-staging`, {
    method: "POST",
    headers,
  });
  await throwIfBad(res, "dlq retry-staging");
  return res.json();
}
