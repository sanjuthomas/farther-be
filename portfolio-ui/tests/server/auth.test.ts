import { Hono } from "hono";
import { describe, expect, it } from "vitest";
import { createAuthMiddleware } from "../../src/server/auth";
import { testConfig } from "../helpers";

describe("createAuthMiddleware", () => {
  it("injects a dev admin when auth is disabled", async () => {
    const app = new Hono();
    app.use("*", createAuthMiddleware(testConfig({ authDisabled: true })));
    app.get("/me", (c) => c.json(c.get("user")));
    const res = await app.request("/me");
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({
      preferredUsername: "dev",
      roles: ["admin"],
    });
  });

  it("rejects missing bearer tokens when auth is enabled", async () => {
    const app = new Hono();
    app.use("*", createAuthMiddleware(testConfig({ authDisabled: false })));
    app.get("/me", (c) => c.json(c.get("user")));
    const res = await app.request("/me");
    expect(res.status).toBe(401);
  });

  it("rejects empty bearer tokens", async () => {
    const app = new Hono();
    app.use("*", createAuthMiddleware(testConfig({ authDisabled: false })));
    app.get("/me", (c) => c.json(c.get("user")));
    const res = await app.request("/me", {
      headers: { Authorization: "Bearer " },
    });
    expect(res.status).toBe(401);
  });
});
