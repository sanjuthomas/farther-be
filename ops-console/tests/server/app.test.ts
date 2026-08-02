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
    ]) {
      const res = await app.request(path);
      expect(res.status, path).toBe(200);
      await res.json();
    }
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
