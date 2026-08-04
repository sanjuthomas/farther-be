import { afterEach, describe, expect, it, vi } from "vitest";
import { postFeedArrived } from "../../src/server/ingest";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("postFeedArrived", () => {
  it("posts webhook with bearer token and returns ok on 202", async () => {
    const fetchMock = vi.fn(async () =>
      Response.json({ event_id: "evt-1", status: "accepted" }, { status: 202 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await postFeedArrived({
      ingestApiBaseUrl: "http://ingest-api:8080/",
      accessToken: "tok",
      absolutePath: "/farther-feed/landing/a.zip",
      checksum: "ab".repeat(32),
      eventId: "evt-1",
    });

    expect(result).toEqual({
      ok: true,
      status: 202,
      body: { event_id: "evt-1", status: "accepted" },
    });
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("http://ingest-api:8080/webhooks/v1/feeds/client-portfolio");
    expect(init?.method).toBe("POST");
    const headers = init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok");
    const body = JSON.parse(String(init?.body));
    expect(body.event_id).toBe("evt-1");
    expect(body.source).toBe("ops-console");
    expect(body.feed).toMatchObject({
      absolute_path: "/farther-feed/landing/a.zip",
      checksum_algorithm: "SHA-256",
    });
  });

  it("omits Authorization when accessToken is null and tolerates non-JSON body", async () => {
    const fetchMock = vi.fn(async () => new Response("nope", { status: 500 }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await postFeedArrived({
      ingestApiBaseUrl: "http://ingest-api:8080",
      accessToken: null,
      absolutePath: "/x.zip",
      checksum: "cd".repeat(32),
      eventId: "evt-2",
      source: "test",
    });

    expect(result.ok).toBe(false);
    expect(result.status).toBe(500);
    expect(result.body).toBeNull();
    const headers = fetchMock.mock.calls[0]![1]?.headers as Record<string, string>;
    expect(headers.Authorization).toBeUndefined();
    const body = JSON.parse(String(fetchMock.mock.calls[0]![1]?.body));
    expect(body.source).toBe("test");
  });
});
