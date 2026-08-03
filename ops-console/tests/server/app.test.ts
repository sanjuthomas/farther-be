import { describe, expect, it, vi } from "vitest";
import { createApp } from "../../src/server/app";
import { sampleOverview, testConfig } from "../helpers";

function emptyDeps(overrides: Record<string, unknown> = {}) {
  return {
    config: testConfig(),
    db: { query: vi.fn() } as never,
    portfolioDb: { query: vi.fn() } as never,
    connect: {
      fetchStatus: vi.fn(),
      fetchIncrementingOffset: vi.fn(),
    },
    kafka: {
      fetchPartitionEndOffsets: vi.fn(),
      fetchConsumerGroupLags: vi.fn(),
      disconnect: vi.fn(),
    },
    ...overrides,
  };
}

describe("createApp", () => {
  it("serves health and public config without auth", async () => {
    const app = createApp(emptyDeps());

    const health = await app.request("/health");
    expect(health.status).toBe(200);
    expect(await health.json()).toEqual({ status: "ok" });

    const cfg = await app.request("/api/config");
    expect(cfg.status).toBe(200);
    expect(await cfg.json()).toMatchObject({
      keycloakClientId: "ops-console",
      authDisabled: true,
    });
  });

  it("exposes authenticated metric routes when auth disabled", async () => {
    const overview = sampleOverview();
    const opsQuery = vi.fn(async (sql: string) => {
      if (sql.includes("GROUP BY status")) {
        return {
          rows: [
            { status: "ACCEPTED", count: "1" },
            { status: "PROCESSED", count: "4" },
          ],
        };
      }
      if (sql.includes("INTERVAL '1 hour'") && sql.includes("webhook_event")) {
        return { rows: [{ last1h: "2", last24h: "5" }] };
      }
      if (sql.includes("status = 'ACCEPTED'")) {
        return { rows: [] };
      }
      if (sql.includes("status = 'PROCESSING'") && sql.includes("claimed_at")) {
        return { rows: [] };
      }
      if (sql.includes("FROM ops.webhook_event")) {
        return { rows: [] };
      }
      if (sql.includes("MAX(id)")) {
        return { rows: [{ max_id: "12" }] };
      }
      if (sql.includes("FROM ops.feed_file") && sql.includes("COUNT(*)")) {
        return {
          rows: [{ total: "12", last1h: "3", last24h: "12", zips: "4" }],
        };
      }
      if (sql.includes("FROM ops.feed_dlq")) {
        if (sql.includes("COUNT(*) FILTER")) {
          return { rows: [{ total: "0", last1h: "0", last24h: "0" }] };
        }
        if (sql.includes("GROUP BY status")) {
          return { rows: [] };
        }
        if (sql.includes("GROUP BY error_code")) {
          return { rows: [] };
        }
        return { rows: [] };
      }
      if (sql.includes("PROCESSING")) {
        return { rows: [{ count: "0" }] };
      }
      return { rows: [] };
    });
    const portfolioQuery = vi.fn(async (sql: string) => {
      if (sql.includes("AS advisors")) {
        return {
          rows: [
            {
              advisors: "2",
              clients: "5",
              accounts: "7",
              holdings: "14",
              securities: "6",
              clients_1h: "1",
              clients_24h: "5",
            },
          ],
        };
      }
      if (sql.includes("FROM portfolio.client")) {
        return { rows: [] };
      }
      return { rows: [] };
    });
    const connect = {
      fetchStatus: vi.fn(async () => ({
        connectorState: "RUNNING",
        taskState: "RUNNING",
      })),
      fetchIncrementingOffset: vi.fn(async () => 12),
    };
    const kafka = {
      fetchPartitionEndOffsets: vi.fn(async () => overview.kafka.partitionEndOffsets),
      fetchConsumerGroupLags: vi.fn(async () => []),
      disconnect: vi.fn(),
    };

    const app = createApp(
      emptyDeps({
        config: testConfig({ authDisabled: true }),
        db: { query: opsQuery } as never,
        portfolioDb: { query: portfolioQuery } as never,
        connect,
        kafka,
      }),
    );

    const me = await app.request("/api/me");
    expect(me.status).toBe(200);
    expect(await me.json()).toMatchObject({ user: { roles: ["admin"] } });

    for (const path of [
      "/api/overview",
      "/api/arrival",
      "/api/staging",
      "/api/kafka",
      "/api/portfolio",
      "/api/dlq",
    ]) {
      const res = await app.request(path);
      expect(res.status, path).toBe(200);
      await res.json();
    }
  });

  it("saves a repaired DLQ payload", async () => {
    const live = {
      id: 10,
      dlq_id: 7,
      version_number: 1,
      status: "NEW",
      recorded_at: new Date("2026-08-03T12:00:00.000Z"),
      client_id: "CLT-1",
      event_id: "evt-1",
      webhook_event_id: 3,
      zip_file_name: "a.zip",
      file_name: "CLT-1.json",
      absolute_path: "/x/CLT-1.json",
      payload: '{"client_id":"CLT-1"}',
      error_code: "MALFORMED_JSON",
      detail: "bad",
      kafka_topic: "portfolio",
      kafka_partition: 0,
      kafka_offset: 1,
      attempt_count: 1,
      resubmit_event_id: null,
      related_dlq_id: null,
      in: new Date("2026-08-03T12:00:00.000Z"),
      out: new Date("9999-12-31T23:59:59.000Z"),
    };
    const next = {
      ...live,
      id: 11,
      version_number: 2,
      status: "REPAIRED",
      payload: '{\n  "client_id": "CLT-1"\n}\n',
    };
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql === "BEGIN" || sql === "COMMIT" || sql === "ROLLBACK") return { rows: [] };
        if (sql.includes("FOR UPDATE")) return { rows: [live] };
        if (sql.includes("SELECT NOW()")) {
          return { rows: [{ now: new Date("2026-08-03T13:00:00.000Z") }] };
        }
        if (sql.trimStart().startsWith("UPDATE")) return { rowCount: 1, rows: [] };
        if (sql.trimStart().startsWith("INSERT")) return { rows: [next] };
        return { rows: [] };
      }),
      release: vi.fn(),
    };
    const opsQuery = vi.fn(async (sql: string) => {
      if (sql.includes("ORDER BY version_number DESC")) {
        return {
          rows: [
            {
              version_number: 2,
              status: "REPAIRED",
              related_dlq_id: null,
              in: next.in,
              out: next.out,
              error_code: "MALFORMED_JSON",
              live: true,
            },
            {
              version_number: 1,
              status: "NEW",
              related_dlq_id: null,
              in: live.in,
              out: new Date("2026-08-03T13:00:00.000Z"),
              error_code: "MALFORMED_JSON",
              live: false,
            },
          ],
        };
      }
      return { rows: [] };
    });

    const app = createApp(
      emptyDeps({
        db: { query: opsQuery, connect: vi.fn(async () => client) } as never,
      }),
    );

    const res = await app.request("/api/dlq/7", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload: '{"client_id":"CLT-1"}' }),
    });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.entry.versionNumber).toBe(2);
    expect(body.entry.status).toBe("REPAIRED");
    expect(body.versions).toHaveLength(2);
  });

  it("rejects invalid repaired payload JSON", async () => {
    const app = createApp(emptyDeps());
    const res = await app.request("/api/dlq/7", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload: "not-json" }),
    });
    expect(res.status).toBe(400);
    expect(await res.json()).toMatchObject({ error: "invalid_payload" });
  });

  it("requires auth when enabled", async () => {
    const app = createApp(
      emptyDeps({
        config: testConfig({ authDisabled: false }),
      }),
    );
    const res = await app.request("/api/me");
    expect(res.status).toBe(401);
  });
});
