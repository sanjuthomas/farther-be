# Ops Console

TypeScript **Hono + React** ops UI for arrival, staging, outbox lag, and portfolio snapshot.

|       |                                                                 |
| ----- | --------------------------------------------------------------- |
| URL   | http://localhost:8085                                           |
| Auth  | Keycloak OIDC (Authorization Code + PKCE), client `ops-console` |
| Login | `admin` / `admin`                                               |
| API   | JWT resource server; realm role `admin` required                |

## Panels

| Panel     | Signals                                                                             |
| --------- | ----------------------------------------------------------------------------------- |
| Arrival   | `ops.webhook_event` by status (incl. `FAILED`), queue age, recent / failed receipts |
| Staging   | `ops.feed_file` counts, active `PROCESSING` claims, recent files                    |
| Outbox    | Outbox lag (unprocessed `feed_file`), claimed count, max id                         |
| Portfolio | Current row counts + recent clients from `farther.portfolio.*`                      |

Outbox lag = `COUNT(*) FROM ops.feed_file WHERE processed_at IS NULL` (ETL claimed outbox). UI auto-refresh every **2s**.

```bash
# Overview JSON (bearer token)
curl -s http://localhost:8085/api/overview -H "Authorization: Bearer $TOKEN" | jq

# Local dev (API :8085, Vite :5173)
cd ops-console && npm install && npm run dev
```

## Local tests

```bash
cd ops-console
npm ci
npm test   # Vitest coverage ≥ 80% lines/functions/statements
```

CI: [`.github/workflows/ops-console.yml`](../.github/workflows/ops-console.yml).
