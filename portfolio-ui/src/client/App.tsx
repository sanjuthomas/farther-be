import { useEffect, useState } from "react";
import type { ClientOption, PortfolioResponse } from "../shared/types";
import { fetchAsOfDates, fetchClients, fetchPortfolio, fetchPublicConfig } from "./api";
import {
  beginLogin,
  completeLoginIfNeeded,
  ensureFreshTokens,
  loadTokens,
  logout,
  type PublicConfig,
  type Tokens,
} from "./auth";
import { HoldingsTable } from "./components/HoldingsTable";

export function App() {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [tokens, setTokens] = useState<Tokens | null>(loadTokens());
  const [clients, setClients] = useState<ClientOption[]>([]);
  const [asOfDates, setAsOfDates] = useState<string[]>([]);
  const [clientId, setClientId] = useState("");
  const [asOfDate, setAsOfDate] = useState("");
  const [portfolio, setPortfolio] = useState<PortfolioResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [booting, setBooting] = useState(true);
  const [loadingClients, setLoadingClients] = useState(false);
  const [loadingDates, setLoadingDates] = useState(false);
  const [loadingPortfolio, setLoadingPortfolio] = useState(false);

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

  useEffect(() => {
    if (!config) return;
    if (!config.authDisabled && !tokens) return;
    let cancelled = false;
    (async () => {
      setLoadingClients(true);
      try {
        let active = tokens;
        if (!config.authDisabled) {
          active = await ensureFreshTokens(config);
          if (!cancelled && active.accessToken !== tokens?.accessToken) setTokens(active);
        }
        const rows = await fetchClients(active, config.authDisabled);
        if (cancelled) return;
        setClients(rows);
        setError(null);
        if (rows.length > 0 && !clientId) {
          setClientId(rows[0].clientId);
        }
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        if (!cancelled) {
          setError(msg);
          if (msg === "unauthorized" || msg === "not_authenticated") setTokens(null);
        }
      } finally {
        if (!cancelled) setLoadingClients(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [config, tokens]);

  useEffect(() => {
    if (!config || !clientId) {
      setAsOfDates([]);
      setAsOfDate("");
      return;
    }
    if (!config.authDisabled && !tokens) return;
    let cancelled = false;
    (async () => {
      setLoadingDates(true);
      try {
        let active = tokens;
        if (!config.authDisabled) {
          active = await ensureFreshTokens(config);
          if (!cancelled && active.accessToken !== tokens?.accessToken) setTokens(active);
        }
        const dates = await fetchAsOfDates(active, config.authDisabled, clientId);
        if (cancelled) return;
        setAsOfDates(dates);
        setAsOfDate(dates[0] ?? "");
        setPortfolio(null);
        setError(null);
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        if (!cancelled) {
          setError(msg);
          if (msg === "unauthorized" || msg === "not_authenticated") setTokens(null);
        }
      } finally {
        if (!cancelled) setLoadingDates(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [config, tokens, clientId]);

  async function onLoad() {
    if (!config || !clientId || !asOfDate) return;
    setLoadingPortfolio(true);
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
        if (active.accessToken !== tokens?.accessToken) setTokens(active);
      }
      const result = await fetchPortfolio(active, config.authDisabled, clientId, asOfDate);
      setPortfolio(result);
      setError(null);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      if (msg === "unauthorized" || msg === "not_authenticated") setTokens(null);
    } finally {
      setLoadingPortfolio(false);
    }
  }

  if (booting || !config) {
    return (
      <div className="banner">
        <h1>Portfolio</h1>
        <p className="meta">Loading…</p>
        {error && <p className="error">{error}</p>}
      </div>
    );
  }

  if (!config.authDisabled && !tokens) {
    return (
      <div className="banner">
        <h1>Farther Portfolio</h1>
        <p className="meta">Sign in with Keycloak to view client holdings by as-of date.</p>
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
      <header className="topbar">
        <div>
          <h1>Farther Portfolio</h1>
          <p className="meta">Holdings from portfolio.v_client_holding by client and as-of date.</p>
        </div>
        {!config.authDisabled && (
          <button type="button" onClick={() => void logout(config)}>
            Sign out
          </button>
        )}
      </header>

      <section className="controls">
        <div className="field">
          <label htmlFor="client-id">Client</label>
          <select
            id="client-id"
            value={clientId}
            disabled={loadingClients || clients.length === 0}
            onChange={(e) => setClientId(e.target.value)}
          >
            {clients.length === 0 && <option value="">No clients</option>}
            {clients.map((client) => (
              <option key={client.clientId} value={client.clientId}>
                {client.clientId} — {client.firstName} {client.lastName}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="as-of-date">As of date</label>
          <input
            id="as-of-date"
            type="date"
            value={asOfDate}
            list="as-of-date-options"
            disabled={!clientId || loadingDates}
            onChange={(e) => setAsOfDate(e.target.value)}
          />
          <datalist id="as-of-date-options">
            {asOfDates.map((date) => (
              <option key={date} value={date} />
            ))}
          </datalist>
        </div>
        <button
          type="button"
          disabled={!clientId || !asOfDate || loadingPortfolio}
          onClick={() => void onLoad()}
        >
          {loadingPortfolio ? "Loading…" : "Load"}
        </button>
      </section>

      {error && <p className="error">{error}</p>}

      {portfolio ? (
        <HoldingsTable portfolio={portfolio} />
      ) : (
        <p className="empty">Choose a client and date, then click Load.</p>
      )}
    </div>
  );
}
