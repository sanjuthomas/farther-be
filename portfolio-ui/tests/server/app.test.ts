import { describe, expect, it, vi } from "vitest";
import { createApp } from "../../src/server/app";
import { testConfig } from "../helpers";

describe("createApp", () => {
  it("serves health and public config without auth", async () => {
    const app = createApp({
      config: testConfig(),
      portfolioDb: { query: vi.fn(), end: vi.fn() },
    });

    const health = await app.request("/health");
    expect(health.status).toBe(200);
    expect(await health.json()).toEqual({ status: "ok" });

    const cfg = await app.request("/api/config");
    expect(cfg.status).toBe(200);
    expect(await cfg.json()).toMatchObject({
      keycloakClientId: "portfolio-ui",
      authDisabled: true,
    });
  });

  it("lists clients and as-of dates", async () => {
    const query = vi.fn(async (sql: string) => {
      if (sql.includes("FROM portfolio.client")) {
        return {
          rows: [
            {
              client_id: "CLT-1",
              first_name: "Ada",
              last_name: "King",
              email: "ada@example.com",
            },
          ],
        };
      }
      if (sql.includes("FROM portfolio.account")) {
        return { rows: [{ as_of_date: "2026-08-01" }, { as_of_date: "2026-08-02" }] };
      }
      return { rows: [] };
    });
    const app = createApp({
      config: testConfig(),
      portfolioDb: { query, end: vi.fn() },
    });

    const clients = await app.request("/api/clients");
    expect(clients.status).toBe(200);
    expect(await clients.json()).toEqual({
      clients: [
        {
          clientId: "CLT-1",
          firstName: "Ada",
          lastName: "King",
          email: "ada@example.com",
        },
      ],
    });

    const dates = await app.request("/api/clients/CLT-1/as-of-dates");
    expect(dates.status).toBe(200);
    expect(await dates.json()).toEqual({
      clientId: "CLT-1",
      asOfDates: ["2026-08-01", "2026-08-02"],
    });
  });

  it("loads portfolio from the view and validates query params", async () => {
    const query = vi.fn(async () => ({
      rows: [
        {
          client_id: "CLT-1",
          first_name: "Ada",
          last_name: "King",
          email: "ada@example.com",
          advisor_id: "ADV-1",
          as_of_date: "2026-08-02",
          account_id: "ACC-1",
          account_type: "INDIVIDUAL",
          custodian: "Apex",
          account_status: "ACTIVE",
          cash_balance: "1000.00",
          account_total_value: "5000.00",
          account_version: 2,
          security_id: 9,
          quantity: "10",
          price: "400",
          market_value: "4000",
          cost_basis: "3500",
          holding_version: 2,
          event_timestamp: new Date("2026-08-02T12:00:00Z"),
          ticker: "VTI",
          cusip: "922908769",
          security_description: "Vanguard",
          asset_class: "US_EQUITY",
        },
      ],
    }));
    const app = createApp({
      config: testConfig(),
      portfolioDb: { query, end: vi.fn() },
    });

    const bad = await app.request("/api/portfolio?client_id=CLT-1&as_of_date=bad");
    expect(bad.status).toBe(400);

    const missing = await app.request("/api/portfolio?as_of_date=2026-08-02");
    expect(missing.status).toBe(400);

    const ok = await app.request(
      "/api/portfolio?client_id=CLT-1&as_of_date=2026-08-02",
    );
    expect(ok.status).toBe(200);
    const body = await ok.json();
    expect(body.clientId).toBe("CLT-1");
    expect(body.asOfDate).toBe("2026-08-02");
    expect(body.holdings).toHaveLength(1);
    expect(body.holdings[0].ticker).toBe("VTI");
    expect(query).toHaveBeenCalledWith(
      expect.stringContaining("portfolio.v_client_holding"),
      ["CLT-1", "2026-08-02"],
    );
  });

  it("requires auth when enabled", async () => {
    const app = createApp({
      config: testConfig({ authDisabled: false }),
      portfolioDb: { query: vi.fn(), end: vi.fn() },
    });
    const res = await app.request("/api/clients");
    expect(res.status).toBe(401);
  });
});
