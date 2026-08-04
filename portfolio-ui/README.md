# portfolio-ui

React + TypeScript portfolio read UI (not ops console). Keycloak-authenticated like ops-console.

|       |                                                                  |
| ----- | ---------------------------------------------------------------- |
| URL   | http://localhost:8095                                            |
| Auth  | Keycloak OIDC (Authorization Code + PKCE), client `portfolio-ui` |
| Login | `admin` / `admin` (realm role `admin`)                           |
| Stack | Hono + Vite + React 19 + `pg`                                    |

## What it does

After feeds have loaded:

1. Open http://localhost:8095 and sign in (`admin` / `admin`)
2. Pick a **client** and **as-of date**
3. Click **Load** to show holdings for that feed day

Read model: Postgres view `portfolio.v_client_holding` — latest account/holding for the chosen `as_of_date`, joined on `holding.account_version_number = account.version_number`, with client/security point-in-time at `account.in`. Schema notes: [postgres/README.md](../postgres/README.md).

## API

| Method | Path                                    | Auth | Description                     |
| ------ | --------------------------------------- | ---- | ------------------------------- |
| GET    | `/health`                               | No   | `{ status: "ok" }`              |
| GET    | `/api/config`                           | No   | Issuer + client id              |
| GET    | `/api/clients`                          | Yes  | Client dropdown options         |
| GET    | `/api/clients/:clientId/as-of-dates`    | Yes  | Dates available for that client |
| GET    | `/api/portfolio?client_id=&as_of_date=` | Yes  | Holdings for that day           |

## Local tests

```bash
cd portfolio-ui
npm install
npm test   # coverage gate ≥ 80%
```

## Dev (outside Docker)

```bash
PORTFOLIO_UI_AUTH_DISABLED=true npm run dev
# UI via Vite http://localhost:5174 → proxies /api to :8095
```
