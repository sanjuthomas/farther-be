import { serveStatic } from "@hono/node-server/serve-static";
import { Hono } from "hono";
import { cors } from "hono/cors";
import { createAuthMiddleware } from "./auth.js";
import type { AppConfig } from "./config.js";
import type { PortfolioDb } from "./db.js";
import { listAsOfDates, listClients, loadPortfolio } from "./portfolio.js";

export type AppDeps = {
  config: AppConfig;
  portfolioDb: PortfolioDb;
};

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function createApp(deps: AppDeps): Hono {
  const app = new Hono();
  const requireAuth = createAuthMiddleware(deps.config);

  app.use(
    "/api/*",
    cors({
      origin: ["http://localhost:8095", "http://localhost:5174"],
      allowHeaders: ["Authorization", "Content-Type"],
    }),
  );

  app.get("/health", (c) => c.json({ status: "ok" }));

  app.get("/api/config", (c) =>
    c.json({
      keycloakIssuer: deps.config.keycloakIssuer,
      keycloakClientId: deps.config.keycloakClientId,
      authDisabled: deps.config.authDisabled,
    }),
  );

  const api = new Hono();
  api.use("*", requireAuth);

  api.get("/clients", async (c) => {
    const clients = await listClients(deps.portfolioDb);
    return c.json({ clients });
  });

  api.get("/clients/:clientId/as-of-dates", async (c) => {
    const clientId = c.req.param("clientId");
    const dates = await listAsOfDates(deps.portfolioDb, clientId);
    return c.json({ clientId, asOfDates: dates });
  });

  api.get("/portfolio", async (c) => {
    const clientId = c.req.query("client_id")?.trim() ?? "";
    const asOfDate = c.req.query("as_of_date")?.trim() ?? "";
    if (!clientId) {
      return c.json({ error: "client_id_required" }, 400);
    }
    if (!DATE_RE.test(asOfDate)) {
      return c.json({ error: "as_of_date_invalid", message: "Use YYYY-MM-DD" }, 400);
    }
    const portfolio = await loadPortfolio(deps.portfolioDb, clientId, asOfDate);
    return c.json(portfolio);
  });

  app.route("/api", api);

  if (deps.config.staticDir) {
    app.use(
      "/*",
      serveStatic({
        root: deps.config.staticDir,
        rewriteRequestPath: (p) => (p === "/" ? "/index.html" : p),
      }),
    );
  }

  return app;
}
