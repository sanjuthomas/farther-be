import { useCallback, useEffect, useRef, useState } from "react";
import type { OverviewSnapshot } from "../shared/types";
import { fetchOverview, fetchPublicConfig } from "./api";
import {
  beginLogin,
  completeLoginIfNeeded,
  ensureFreshTokens,
  loadTokens,
  logout,
  type PublicConfig,
  type Tokens,
} from "./auth";
import { ArrivalPanel } from "./components/ArrivalPanel";
import { DlqDetailPage, DlqListPage } from "./components/DlqPage";
import { OutboxPanel } from "./components/OutboxPanel";
import { PortfolioPanel } from "./components/PortfolioPanel";
import { StagingPanel } from "./components/StagingPanel";

const REFRESH_MS = 2000;

type Route = { page: "overview" } | { page: "dlq" } | { page: "dlq-detail"; dlqId: number };

function parseHash(): Route {
  const raw = window.location.hash.replace(/^#\/?/, "");
  if (raw === "dlq" || raw.startsWith("dlq?")) {
    return { page: "dlq" };
  }
  const detail = /^dlq\/(\d+)$/.exec(raw);
  if (detail) {
    return { page: "dlq-detail", dlqId: Number(detail[1]) };
  }
  return { page: "overview" };
}

function navigate(route: Route) {
  if (route.page === "overview") {
    window.location.hash = "";
  } else if (route.page === "dlq") {
    window.location.hash = "#/dlq";
  } else {
    window.location.hash = `#/dlq/${route.dlqId}`;
  }
}

export function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [tokens, setTokens] = useState<Tokens | null>(loadTokens());
  const [overview, setOverview] = useState<OverviewSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [booting, setBooting] = useState(true);
  const [route, setRoute] = useState<Route>(() => parseHash());
  const refreshInFlight = useRef(false);

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const cfg = await fetchPublicConfig();
        if (cancelled) return;
        setConfig(cfg);
        if (cfg.authDisabled) {
          setTokens(null);
        } else {
          const t = await completeLoginIfNeeded(cfg);
          if (!cancelled) setTokens(t);
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setBooting(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const refresh = useCallback(async () => {
    if (!config) return;
    if (!config.authDisabled && !tokens) return;
    if (route.page !== "overview") return;
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
        if (active.accessToken !== tokens?.accessToken) {
          setTokens(active);
        }
      }
      const snap = await fetchOverview(active, config.authDisabled);
      setOverview(snap);
      setError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      if (msg === "unauthorized" || msg === "not_authenticated") {
        setTokens(null);
      }
    } finally {
      refreshInFlight.current = false;
    }
  }, [config, tokens, route.page]);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => window.clearInterval(id);
  }, [refresh]);

  if (booting || !config) {
    return (
      <div className="banner">
        <h1>Ops Console</h1>
        <p className="meta">Loading…</p>
        {error && <p className="error">{error}</p>}
      </div>
    );
  }

  if (!config.authDisabled && !tokens) {
    return (
      <div className="banner">
        <h1>Farther Ops Console</h1>
        <p className="meta">
          Sign in with Keycloak to view arrival, staging, outbox, portfolio, and DLQ.
        </p>
        {error && <p className="error">{error}</p>}
        <p style={{ marginTop: "1.25rem" }}>
          <button type="button" onClick={() => void beginLogin(config)}>
            Sign in
          </button>
        </p>
      </div>
    );
  }

  const onOverview = route.page === "overview";

  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1>Ops Console</h1>
          <p className="meta">
            {onOverview
              ? `Arrival · Staging · Outbox · Portfolio${
                  overview
                    ? ` · refreshed ${new Date(overview.generatedAt).toLocaleTimeString()}`
                    : ""
                }`
              : "Dead-letter queue · repair payload versions"}
          </p>
          <nav className="nav" aria-label="Ops sections">
            <button
              type="button"
              className={`nav-link ${onOverview ? "active" : ""}`}
              onClick={() => navigate({ page: "overview" })}
            >
              Overview
            </button>
            <button
              type="button"
              className={`nav-link ${!onOverview ? "active" : ""}`}
              onClick={() => navigate({ page: "dlq" })}
            >
              DLQ
            </button>
          </nav>
        </div>
        <div className="actions">
          {onOverview && (
            <button type="button" className="ghost" onClick={() => void refresh()}>
              Refresh
            </button>
          )}
          {!config.authDisabled && (
            <button type="button" className="ghost" onClick={() => void logout(config)}>
              Sign out
            </button>
          )}
        </div>
      </header>

      {error && onOverview && <p className="error">{error}</p>}

      {route.page === "overview" && overview && (
        <div className="stages">
          <ArrivalPanel data={overview.arrival} />
          <StagingPanel data={overview.staging} />
          <OutboxPanel data={overview.outbox} />
          <PortfolioPanel data={overview.portfolio} />
        </div>
      )}

      {route.page === "dlq" && (
        <div className="stages">
          <DlqListPage
            config={config}
            tokens={tokens}
            onOpenEntry={(dlqId) => navigate({ page: "dlq-detail", dlqId })}
          />
        </div>
      )}

      {route.page === "dlq-detail" && (
        <div className="stages">
          <DlqDetailPage
            config={config}
            tokens={tokens}
            dlqId={route.dlqId}
            onBack={() => navigate({ page: "dlq" })}
            onOpenEntry={(id) => navigate({ page: "dlq-detail", dlqId: id })}
          />
        </div>
      )}

      {onOverview && (
        <p className="footer-note">
          Auto-refresh every 2s. Open <strong>DLQ</strong> to repair, select, and resubmit poison
          feeds; monitor advances RESUBMITTED → PROCESSED or ERRORED.
        </p>
      )}
    </div>
  );
}
