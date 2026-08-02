import { Hono } from "hono";
import { cors } from "hono/cors";
import { serveStatic } from "@hono/node-server/serve-static";
import type { AppConfig } from "./config.js";
import { createAuthMiddleware } from "./auth.js";
import type { ConnectClient } from "./connect.js";
import type { Db } from "./db.js";
import type { KafkaMetricsClient } from "./kafka.js";
import { fetchArrivalSnapshot } from "./metrics/arrival.js";
import { fetchKafkaSnapshot } from "./metrics/kafka.js";
import { fetchOverview } from "./metrics/overview.js";
import { fetchPortfolioSnapshot } from "./metrics/portfolio.js";
import { fetchStagingSnapshot } from "./metrics/staging.js";

export type AppDeps = {
  config: AppConfig;
  db: Db;
  portfolioDb: Db;
  connect: ConnectClient;
  kafka: KafkaMetricsClient;
};

export function createApp(deps: AppDeps): Hono {
  const app = new Hono();
  const requireAuth = createAuthMiddleware(deps.config);

  app.use(
    "/api/*",
    cors({
      origin: ["http://localhost:8085", "http://localhost:5173"],
      allowHeaders: ["Authorization", "Content-Type"],
    }),
  );

  app.get("/health", (c) => c.json({ status: "ok" }));

  app.get("/api/config", (c) =>
    c.json({
      keycloakIssuer: deps.config.keycloakIssuer,
      keycloakClientId: "ops-console",
      authDisabled: deps.config.authDisabled,
    }),
  );

  const api = new Hono();
  api.use("*", requireAuth);

  api.get("/me", (c) => c.json({ user: c.get("user") }));

  api.get("/overview", async (c) => {
    const snap = await fetchOverview(
      deps.db,
      deps.portfolioDb,
      deps.connect,
      deps.kafka,
      deps.config,
    );
    return c.json(snap);
  });

  api.get("/arrival", async (c) => c.json(await fetchArrivalSnapshot(deps.db)));

  api.get("/staging", async (c) => c.json(await fetchStagingSnapshot(deps.db)));

  api.get("/kafka", async (c) =>
    c.json(
      await fetchKafkaSnapshot(
        deps.db,
        deps.connect,
        deps.kafka,
        deps.config.kafkaTopic,
        deps.config.connectorName,
      ),
    ),
  );

  api.get("/portfolio", async (c) =>
    c.json(await fetchPortfolioSnapshot(deps.portfolioDb)),
  );

  app.route("/api", api);

  if (deps.config.staticDir) {
    app.use(
      "/*",
      serveStatic({
        root: deps.config.staticDir,
        rewriteRequestPath: (path) => (path === "/" ? "/index.html" : path),
      }),
    );
  }

  return app;
}
