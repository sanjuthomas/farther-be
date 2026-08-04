import { afterEach, describe, expect, it, vi } from "vitest";
import {
  fetchDlqDetail,
  fetchDlqList,
  fetchOverview,
  fetchPublicConfig,
  resubmitDlqs,
  saveDlqPayload,
} from "../../src/client/api";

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

  it("fetches DLQ list and detail", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ total: 1, entries: [] }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ entry: { dlqId: 7 }, versions: [] }),
      });
    vi.stubGlobal("fetch", fetchMock);

    await expect(fetchDlqList(null, true)).resolves.toMatchObject({ total: 1 });
    await expect(fetchDlqDetail(null, true, 7)).resolves.toMatchObject({
      entry: { dlqId: 7 },
    });
  });

  it("saves repaired payload and resubmits", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ entry: { status: "REPAIRED" }, versions: [] }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ eventId: "e1", entries: [] }),
      });
    vi.stubGlobal("fetch", fetchMock);

    await expect(saveDlqPayload(null, true, 7, "{}")).resolves.toMatchObject({
      entry: { status: "REPAIRED" },
    });
    await expect(resubmitDlqs(null, true, [7, 8])).resolves.toMatchObject({
      eventId: "e1",
    });
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/dlq/resubmit",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ dlqIds: [7, 8] }),
      }),
    );
  });

  it("surfaces DLQ API error message body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: false,
        status: 409,
        json: async () => ({ message: "conflict detail" }),
      }),
    );
    await expect(fetchDlqList(null, true)).rejects.toThrow("conflict detail");
  });

  it("falls back to error code then status label", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce({
          ok: false,
          status: 400,
          json: async () => ({ error: "invalid_payload" }),
        })
        .mockResolvedValueOnce({
          ok: false,
          status: 502,
          json: async () => {
            throw new Error("not json");
          },
        }),
    );
    await expect(saveDlqPayload(null, true, 1, "{}")).rejects.toThrow("invalid_payload");
    await expect(resubmitDlqs(null, true, [1])).rejects.toThrow("dlq resubmit 502");
  });

  it("maps unauthorized DLQ calls", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 401 }));
    await expect(
      fetchDlqDetail({ accessToken: "t", expiresAt: 1 }, false, 3),
    ).rejects.toThrow("unauthorized");
  });
});
