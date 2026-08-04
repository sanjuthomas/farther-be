# Ops Console

TypeScript **Hono + React** ops UI for arrival, staging, outbox lag, portfolio snapshot, and DLQ.

|       |                                                                 |
| ----- | --------------------------------------------------------------- |
| URL   | http://localhost:8085                                           |
| Auth  | Keycloak OIDC (Authorization Code + PKCE), client `ops-console` |
| Login | `admin` / `admin`                                               |
| API   | JWT resource server; realm role `admin` required                |
| DB    | `farther` (`ops.*` + `portfolio.*` counts)                      |

## Panels

| Panel     | Signals                                                                                             |
| --------- | --------------------------------------------------------------------------------------------------- |
| Arrival   | `ops.webhook_event` by status (incl. `FAILED`), queue age, recent / failed receipts                 |
| Staging   | `ops.feed_file` counts, active `PROCESSING` claims, recent files                                    |
| Outbox    | Outbox lag (unprocessed `feed_file`), claimed count, max id, **checksum skips (24h)** + recent list |
| Portfolio | Current row counts + recent clients from `farther.portfolio.*`                                      |
| DLQ       | `#/dlq` — list/detail, repair payload, resubmit, requeue outbox, retry staging                      |

Outbox lag = `COUNT(*) FROM ops.feed_file WHERE processed_at IS NULL` (ETL claimed outbox). UI auto-refresh every **2s**.

### DLQ page (`#/dlq`)

| Action             | When                                    | Behavior                                                                                                                       |
| ------------------ | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| **Repair**         | Live row `NEW` / `ERRORED`              | Edit payload → save closes live row and inserts next DLQ version as `REPAIRED`                                                 |
| **Resubmit**       | Select `REPAIRED` rows                  | Write zip under landing, POST ingest webhook (user JWT), mark `RESUBMITTED`; monitor → `PROCESSED` or `ERRORED(related)`       |
| **Requeue outbox** | `TRANSIENT_EXHAUSTED` + `NEW`/`ERRORED` | `POST /api/dlq/:dlqId/requeue` clears related `feed_file.processed_at` / `attempt_count` so ETL retries; marks DLQ `PROCESSED` |
| **Retry staging**  | `STAGING_FAILED` + `NEW`/`ERRORED`      | `POST /api/dlq/:dlqId/retry-staging` resets webhook to `ACCEPTED` (clears attempt budget / `failed_at`); marks DLQ `PROCESSED` |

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
