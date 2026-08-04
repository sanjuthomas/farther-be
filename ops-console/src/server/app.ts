import { Hono } from "hono";
import { cors } from "hono/cors";
import { serveStatic } from "@hono/node-server/serve-static";
import type { AppConfig } from "./config.js";
import { createAuthMiddleware } from "./auth.js";
import type { AuthUser } from "./auth.js";
import type { Db } from "./db.js";
import { fetchArrivalSnapshot } from "./metrics/arrival.js";
import {
  DlqConflictError,
  DlqInvalidStateError,
  DlqNotFoundError,
  fetchDlqList,
  fetchDlqVersionHistory,
  fetchLiveDlqEntry,
  saveRepairedDlqPayload,
} from "./metrics/dlq.js";
import { fetchOutboxSnapshot } from "./metrics/outbox.js";
import { fetchOverview } from "./metrics/overview.js";
import { fetchPortfolioSnapshot } from "./metrics/portfolio.js";
import { fetchStagingSnapshot } from "./metrics/staging.js";
import { ResubmitIngestError, ResubmitValidationError, resubmitRepairedDlqs } from "./resubmit.js";
import { OutboxRequeueError, requeueOutboxFromTransientDlq } from "./metrics/outboxRequeue.js";
import { StagingRetryError, retryStagingFromFailedDlq } from "./metrics/stagingRetry.js";

export type AppDeps = {
  config: AppConfig;
  db: Db;
  portfolioDb: Db;
};

function validateRepairedPayload(raw: unknown): string {
  if (typeof raw !== "string") {
    throw new PayloadValidationError("payload must be a string");
  }
  const trimmed = raw.trim();
  if (!trimmed) {
    throw new PayloadValidationError("payload must not be empty");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new PayloadValidationError("payload must be valid JSON");
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new PayloadValidationError("payload must be a JSON object");
  }
  // Canonicalize so stored text is stable pretty JSON.
  return `${JSON.stringify(parsed, null, 2)}\n`;
}

class PayloadValidationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "PayloadValidationError";
  }
}

/** Actor label stored on ops.feed_dlq.mutated_by for repair / resubmit / requeue. */
export function actorFromUser(user: AuthUser): string {
  const name = user.preferredUsername?.trim();
  if (name) {
    return name;
  }
  const sub = user.sub?.trim();
  return sub || "unknown";
}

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
    const snap = await fetchOverview(deps.db, deps.portfolioDb);
    return c.json(snap);
  });

  api.get("/arrival", async (c) => c.json(await fetchArrivalSnapshot(deps.db)));

  api.get("/staging", async (c) => c.json(await fetchStagingSnapshot(deps.db)));

  api.get("/outbox", async (c) => c.json(await fetchOutboxSnapshot(deps.db)));

  api.get("/portfolio", async (c) => c.json(await fetchPortfolioSnapshot(deps.portfolioDb)));

  api.get("/dlq", async (c) => c.json(await fetchDlqList(deps.db)));

  api.post("/dlq/resubmit", async (c) => {
    let body: { dlqIds?: unknown };
    try {
      body = await c.req.json();
    } catch {
      return c.json({ error: "invalid_json_body" }, 400);
    }
    if (!Array.isArray(body.dlqIds) || body.dlqIds.length === 0) {
      return c.json({ error: "invalid_dlq_ids", message: "dlqIds must be a non-empty array" }, 400);
    }
    const dlqIds: number[] = [];
    for (const raw of body.dlqIds) {
      const n = typeof raw === "number" ? raw : Number(raw);
      if (!Number.isInteger(n) || n < 1) {
        return c.json(
          { error: "invalid_dlq_ids", message: "each dlqId must be a positive integer" },
          400,
        );
      }
      dlqIds.push(n);
    }

    const authHeader = c.req.header("Authorization");
    const accessToken = authHeader?.startsWith("Bearer ")
      ? authHeader.slice("Bearer ".length).trim()
      : null;
    if (!deps.config.authDisabled && !accessToken) {
      return c.json({ error: "missing_bearer_token" }, 401);
    }

    try {
      const result = await resubmitRepairedDlqs({
        db: deps.db,
        landingDir: deps.config.feedLandingDir,
        ingestApiBaseUrl: deps.config.ingestApiBaseUrl,
        accessToken,
        dlqIds,
        mutatedBy: actorFromUser(c.get("user")),
      });
      return c.json(result);
    } catch (err) {
      if (err instanceof ResubmitValidationError) {
        return c.json({ error: "invalid_resubmit", message: err.message }, 400);
      }
      if (err instanceof DlqNotFoundError) {
        return c.json({ error: "not_found", message: err.message }, 404);
      }
      if (err instanceof DlqInvalidStateError || err instanceof DlqConflictError) {
        return c.json({ error: "invalid_state", message: err.message }, 409);
      }
      if (err instanceof ResubmitIngestError) {
        return c.json(
          { error: "ingest_rejected", message: err.message, status: err.status, body: err.body },
          502,
        );
      }
      throw err;
    }
  });

  api.get("/dlq/:dlqId", async (c) => {
    const dlqId = Number(c.req.param("dlqId"));
    if (!Number.isInteger(dlqId) || dlqId < 1) {
      return c.json({ error: "invalid_dlq_id" }, 400);
    }
    const entry = await fetchLiveDlqEntry(deps.db, dlqId);
    if (!entry) {
      return c.json({ error: "not_found" }, 404);
    }
    const versions = await fetchDlqVersionHistory(deps.db, dlqId);
    return c.json({ entry, versions });
  });

  api.post("/dlq/:dlqId/requeue", async (c) => {
    const dlqId = Number(c.req.param("dlqId"));
    if (!Number.isInteger(dlqId) || dlqId < 1) {
      return c.json({ error: "invalid_dlq_id" }, 400);
    }
    try {
      const result = await requeueOutboxFromTransientDlq(
        deps.db,
        dlqId,
        actorFromUser(c.get("user")),
      );
      const versions = await fetchDlqVersionHistory(deps.db, dlqId);
      return c.json({
        feedFileId: result.feedFileId,
        entry: result.entry,
        versions,
      });
    } catch (err) {
      if (err instanceof DlqNotFoundError) {
        return c.json({ error: "not_found", message: err.message }, 404);
      }
      if (err instanceof DlqInvalidStateError || err instanceof DlqConflictError) {
        return c.json({ error: "invalid_state", message: err.message }, 409);
      }
      if (err instanceof OutboxRequeueError) {
        return c.json({ error: "requeue_failed", message: err.message }, 409);
      }
      throw err;
    }
  });

  api.post("/dlq/:dlqId/retry-staging", async (c) => {
    const dlqId = Number(c.req.param("dlqId"));
    if (!Number.isInteger(dlqId) || dlqId < 1) {
      return c.json({ error: "invalid_dlq_id" }, 400);
    }
    try {
      const result = await retryStagingFromFailedDlq(deps.db, dlqId, actorFromUser(c.get("user")));
      const versions = await fetchDlqVersionHistory(deps.db, dlqId);
      return c.json({
        webhookEventId: result.webhookEventId,
        entry: result.entry,
        versions,
      });
    } catch (err) {
      if (err instanceof DlqNotFoundError) {
        return c.json({ error: "not_found", message: err.message }, 404);
      }
      if (err instanceof DlqInvalidStateError || err instanceof DlqConflictError) {
        return c.json({ error: "invalid_state", message: err.message }, 409);
      }
      if (err instanceof StagingRetryError) {
        return c.json({ error: "retry_staging_failed", message: err.message }, 409);
      }
      throw err;
    }
  });

  api.put("/dlq/:dlqId", async (c) => {
    const dlqId = Number(c.req.param("dlqId"));
    if (!Number.isInteger(dlqId) || dlqId < 1) {
      return c.json({ error: "invalid_dlq_id" }, 400);
    }
    let body: { payload?: unknown };
    try {
      body = await c.req.json();
    } catch {
      return c.json({ error: "invalid_json_body" }, 400);
    }
    let payload: string;
    try {
      payload = validateRepairedPayload(body.payload);
    } catch (err) {
      if (err instanceof PayloadValidationError) {
        return c.json({ error: "invalid_payload", message: err.message }, 400);
      }
      throw err;
    }
    try {
      const entry = await saveRepairedDlqPayload(
        deps.db,
        dlqId,
        payload,
        actorFromUser(c.get("user")),
      );
      const versions = await fetchDlqVersionHistory(deps.db, dlqId);
      return c.json({ entry, versions });
    } catch (err) {
      if (err instanceof DlqNotFoundError) {
        return c.json({ error: "not_found" }, 404);
      }
      if (err instanceof DlqConflictError) {
        return c.json({ error: "conflict", message: err.message }, 409);
      }
      if (err instanceof DlqInvalidStateError) {
        return c.json({ error: "invalid_state", message: err.message }, 409);
      }
      throw err;
    }
  });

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
