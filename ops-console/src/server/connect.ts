import type { AppConfig } from "./config.js";

export type ConnectorStatus = {
  connectorState: string | null;
  taskState: string | null;
};

export type ConnectClient = {
  fetchStatus: () => Promise<ConnectorStatus>;
  fetchIncrementingOffset: () => Promise<number | null>;
};

type StatusJson = {
  connector?: { state?: string };
  tasks?: Array<{ state?: string }>;
};

type OffsetsJson = {
  offsets?: Array<{
    offset?: { incrementing?: number | string };
  }>;
};

const CONNECT_TIMEOUT_MS = 3_000;

async function connectFetch(url: string): Promise<Response> {
  return fetch(url, { signal: AbortSignal.timeout(CONNECT_TIMEOUT_MS) });
}

export function createConnectClient(config: AppConfig): ConnectClient {
  const base = config.connectUrl.replace(/\/$/, "");
  const name = encodeURIComponent(config.connectorName);

  return {
    async fetchStatus(): Promise<ConnectorStatus> {
      try {
        const res = await connectFetch(`${base}/connectors/${name}/status`);
        if (!res.ok) {
          return { connectorState: `HTTP_${res.status}`, taskState: null };
        }
        const body = (await res.json()) as StatusJson;
        return {
          connectorState: body.connector?.state ?? null,
          taskState: body.tasks?.[0]?.state ?? null,
        };
      } catch {
        return { connectorState: "UNREACHABLE", taskState: null };
      }
    },

    async fetchIncrementingOffset(): Promise<number | null> {
      try {
        const res = await connectFetch(`${base}/connectors/${name}/offsets`);
        if (!res.ok) {
          return null;
        }
        const body = (await res.json()) as OffsetsJson;
        const raw = body.offsets?.[0]?.offset?.incrementing;
        if (raw === undefined || raw === null) {
          return null;
        }
        const n = typeof raw === "number" ? raw : Number(raw);
        return Number.isFinite(n) ? n : null;
      } catch {
        return null;
      }
    },
  };
}
