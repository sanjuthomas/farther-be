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
import { KafkaPanel } from "./components/KafkaPanel";
import { PortfolioPanel } from "./components/PortfolioPanel";
import { StagingPanel } from "./components/StagingPanel";

const REFRESH_MS = 2000;

export function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [tokens, setTokens] = useState<Tokens | null>(loadTokens());
  const [overview, setOverview] = useState<OverviewSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [booting, setBooting] = useState(true);
  const refreshInFlight = useRef(false);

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
  }, [config, tokens]);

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
          Sign in with Keycloak to view arrival, staging, Kafka, and portfolio status.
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

  return (
    <div className="shell">
      <header className="top">
        <div>
          <h1>Ops Console</h1>
          <p className="meta">
            Arrival · Staging · Kafka · Portfolio
            {overview ? ` · refreshed ${new Date(overview.generatedAt).toLocaleTimeString()}` : ""}
          </p>
        </div>
        <div className="actions">
          <button type="button" className="ghost" onClick={() => void refresh()}>
            Refresh
          </button>
          {!config.authDisabled && (
            <button type="button" className="ghost" onClick={() => void logout(config)}>
              Sign out
            </button>
          )}
        </div>
      </header>

      {error && <p className="error">{error}</p>}

      {overview && (
        <div className="stages">
          <ArrivalPanel data={overview.arrival} />
          <StagingPanel data={overview.staging} />
          <KafkaPanel data={overview.kafka} />
          <PortfolioPanel data={overview.portfolio} />
        </div>
      )}

      <p className="footer-note">
        Auto-refresh every 2s. DLQ / poison handling comes after this console is solid.
      </p>
    </div>
  );
}
