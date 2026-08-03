import { serve } from "@hono/node-server";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createApp } from "./app.js";
import { loadConfig } from "./config.js";
import { createDb, createPortfolioDb } from "./db.js";
import { startResubmitMonitor } from "./resubmitMonitor.js";

const config = loadConfig();
const db = createDb(config);
const portfolioDb = createPortfolioDb(config);

const here = path.dirname(fileURLToPath(import.meta.url));
const defaultStatic = path.resolve(here, "../client");
if (!config.staticDir && process.env.NODE_ENV === "production") {
  config.staticDir = defaultStatic;
}

const app = createApp({ config, db, portfolioDb });
const monitor = startResubmitMonitor({
  opsDb: db,
  portfolioDb,
  intervalMs: config.resubmitMonitorIntervalMs,
});

const server = serve({ fetch: app.fetch, port: config.port }, (info) => {
  console.log(`ops-console listening on http://localhost:${info.port}`);
});

async function shutdown() {
  console.log("shutting down…");
  monitor.stop();
  await Promise.all([db.end(), portfolioDb.end()]);
  server.close();
  process.exit(0);
}

process.on("SIGINT", () => void shutdown());
process.on("SIGTERM", () => void shutdown());
