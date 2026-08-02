import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fetchAsOfDates,
  fetchClients,
  fetchPortfolio,
  fetchPublicConfig,
} from "../../src/client/api";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("fetches public config", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          keycloakIssuer: "http://localhost:8083/realms/farther",
          keycloakClientId: "portfolio-ui",
          authDisabled: true,
        }),
      ),
    );
    await expect(fetchPublicConfig()).resolves.toMatchObject({
      keycloakClientId: "portfolio-ui",
    });
  });

  it("fetches clients, dates, and portfolio with bearer token", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo) => {
      const url = String(input);
      if (url === "/api/clients") {
        return Response.json({
          clients: [
            {
              clientId: "CLT-1",
              firstName: "Ada",
              lastName: "King",
              email: "a@example.com",
            },
          ],
        });
      }
      if (url.includes("/as-of-dates")) {
        return Response.json({ asOfDates: ["2026-08-02"] });
      }
      return Response.json({
        clientId: "CLT-1",
        asOfDate: "2026-08-02",
        holdings: [],
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const tokens = { accessToken: "t", expiresAt: Date.now() + 60_000 };
    await expect(fetchClients(tokens, false)).resolves.toHaveLength(1);
    await expect(fetchAsOfDates(tokens, false, "CLT-1")).resolves.toEqual([
      "2026-08-02",
    ]);
    await expect(fetchPortfolio(tokens, false, "CLT-1", "2026-08-02")).resolves.toEqual({
      clientId: "CLT-1",
      asOfDate: "2026-08-02",
      holdings: [],
    });
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      headers: { Authorization: "Bearer t" },
    });
  });
});
