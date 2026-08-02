import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchOverview, fetchPublicConfig } from "../../src/client/api";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("client api", () => {
  it("loads public config", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          keycloakIssuer: "http://kc",
          keycloakClientId: "ops-console",
          authDisabled: false,
        }),
      }),
    );
    await expect(fetchPublicConfig()).resolves.toMatchObject({
      keycloakClientId: "ops-console",
    });
  });

  it("throws on config failure", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500 }));
    await expect(fetchPublicConfig()).rejects.toThrow("config 500");
  });

  it("requires token unless auth disabled", async () => {
    await expect(fetchOverview(null, false)).rejects.toThrow("not_authenticated");
  });

  it("maps unauthorized overview", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));
    await expect(
      fetchOverview({ accessToken: "t", expiresAt: 1 }, false),
    ).rejects.toThrow("unauthorized");
  });

  it("returns overview json", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ generatedAt: "x" }),
      }),
    );
    await expect(fetchOverview(null, true)).resolves.toEqual({ generatedAt: "x" });
  });

  it("throws on other overview errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
    await expect(fetchOverview(null, true)).rejects.toThrow("overview 503");
  });
});
