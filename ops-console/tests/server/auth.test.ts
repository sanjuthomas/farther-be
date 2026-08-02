import { beforeEach, describe, expect, it, vi } from "vitest";

const jwtVerify = vi.fn();
const createRemoteJWKSet = vi.fn(() => ({}));

vi.mock("jose", () => ({
  createRemoteJWKSet: (...args: unknown[]) => createRemoteJWKSet(...args),
  jwtVerify: (...args: unknown[]) => jwtVerify(...args),
}));

import { createAuthMiddleware } from "../../src/server/auth";
import { testConfig } from "../helpers";

function mockContext(authHeader?: string) {
  const store = new Map<string, unknown>();
  return {
    req: {
      header: (name: string) =>
        name.toLowerCase() === "authorization" ? authHeader : undefined,
    },
    set: (k: string, v: unknown) => store.set(k, v),
    get: (k: string) => store.get(k),
    json: (body: unknown, status?: number) => ({ body, status: status ?? 200 }),
    _store: store,
  };
}

describe("createAuthMiddleware", () => {
  beforeEach(() => {
    jwtVerify.mockReset();
    createRemoteJWKSet.mockClear();
  });

  it("bypasses JWT when authDisabled", async () => {
    const mw = createAuthMiddleware(testConfig({ authDisabled: true }));
    const c = mockContext();
    const next = vi.fn(async () => undefined);
    await mw(c as never, next);
    expect(next).toHaveBeenCalled();
    expect(c.get("user")).toMatchObject({ sub: "dev", roles: ["admin"] });
  });

  it("rejects missing or empty bearer", async () => {
    const mw = createAuthMiddleware(testConfig({ authDisabled: false }));
    const next = vi.fn();
    let res = await mw(mockContext() as never, next);
    expect(res).toMatchObject({ status: 401 });
    res = await mw(mockContext("Bearer ") as never, next);
    expect(res).toMatchObject({ status: 401 });
    expect(next).not.toHaveBeenCalled();
  });

  it("rejects non-admin and invalid tokens", async () => {
    const mw = createAuthMiddleware(testConfig({ authDisabled: false }));
    const next = vi.fn();

    jwtVerify.mockResolvedValueOnce({
      payload: { sub: "u1", realm_access: { roles: ["user"] } },
    });
    let res = await mw(mockContext("Bearer tok") as never, next);
    expect(res).toMatchObject({ status: 403 });

    jwtVerify.mockRejectedValueOnce(new Error("bad"));
    res = await mw(mockContext("Bearer tok") as never, next);
    expect(res).toMatchObject({ status: 401 });
  });

  it("accepts admin JWT", async () => {
    const mw = createAuthMiddleware(testConfig({ authDisabled: false }));
    const c = mockContext("Bearer good");
    const next = vi.fn(async () => undefined);
    jwtVerify.mockResolvedValueOnce({
      payload: {
        sub: "42",
        preferred_username: "admin",
        realm_access: { roles: ["admin"] },
      },
    });
    await mw(c as never, next);
    expect(next).toHaveBeenCalled();
    expect(c.get("user")).toEqual({
      sub: "42",
      preferredUsername: "admin",
      roles: ["admin"],
    });
  });
});
