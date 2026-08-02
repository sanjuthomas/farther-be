import { afterEach, describe, expect, it, vi } from "vitest";
import { createConnectClient } from "../../src/server/connect";
import { testConfig } from "../helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("createConnectClient", () => {
  it("parses connector status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          connector: { state: "RUNNING" },
          tasks: [{ state: "RUNNING" }],
        }),
      }),
    );
    const client = createConnectClient(testConfig({ connectUrl: "http://connect/" }));
    await expect(client.fetchStatus()).resolves.toEqual({
      connectorState: "RUNNING",
      taskState: "RUNNING",
    });
  });

  it("maps non-ok status and unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
    const client = createConnectClient(testConfig());
    await expect(client.fetchStatus()).resolves.toEqual({
      connectorState: "HTTP_503",
      taskState: null,
    });

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("boom")));
    await expect(client.fetchStatus()).resolves.toEqual({
      connectorState: "UNREACHABLE",
      taskState: null,
    });
  });

  it("parses incrementing offsets", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ offsets: [{ offset: { incrementing: "24" } }] }),
      }),
    );
    const client = createConnectClient(testConfig());
    await expect(client.fetchIncrementingOffset()).resolves.toBe(24);

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 404 }));
    await expect(client.fetchIncrementingOffset()).resolves.toBeNull();

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ offsets: [{ offset: {} }] }),
      }),
    );
    await expect(client.fetchIncrementingOffset()).resolves.toBeNull();

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("net")));
    await expect(client.fetchIncrementingOffset()).resolves.toBeNull();
  });
});
