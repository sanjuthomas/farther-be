# farther-be — Agent / Contributor Guide

## Purpose

Client portfolio feed ingest path for a wealth-management platform.

- A zip of per-client JSON files lands on disk.
- A webhook notifies `ingest-api` (checksum verification today).
- Postgres holds a versioned portfolio write schema (`portfolio.*`); ETL / unzip into tables is next.

## Services

| Service | Stack | Port | Role |
|---|---|---|---|
| `postgres` | PostgreSQL 16 | `5432` | Portfolio write store (`farther`/`farther`/`farther`) |
| `keycloak` | Keycloak | `8083` | IdP (realm `farther`) |
| `harness` | Python FastAPI + HTML | `8081` | Test UI: generate zip, call webhook |
| `ingest-api` | Spring Boot 4.1.0 | `8080` | JWT-secured webhook receiver |

Bring everything up with:

```bash
docker compose up --build
```

## Auth model

- **Harness UI:** OAuth2 / OIDC **Authorization Code + PKCE** against Keycloak.
- **ingest-api:** OAuth2 **Resource Server** (JWT). Only realm role `admin` may `POST` the webhook.
- Dev user: `admin` / `admin` (realm role `admin`).
- Harness UI uses Authorization Code + PKCE. Direct access (password) grant is also enabled on the `harness` client for local smoke/automation only.
- Harness must call Keycloak token endpoints on the same public issuer base URL (`http://localhost:8083`) so refresh tokens validate. Do not use `http://keycloak:8080` for token refresh.

## Webhook contract

```http
POST /webhooks/v1/feeds/client-portfolio
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{
  "event_id": "uuid",
  "event_type": "feed.arrived",
  "occurred_at": "2026-08-01T17:40:00Z",
  "source": "harness",
  "feed": {
    "absolute_path": "/tmp/client-portfolio-20260801T174000Z.zip",
    "checksum": "<hex>",
    "checksum_algorithm": "SHA-256"
  }
}
```

Response on success: `202 Accepted` with `{ "event_id", "status": "accepted" }`.

`ingest-api` reads the file at `absolute_path`, recomputes the checksum with the provided algorithm, and compares it to the harness checksum. On mismatch it returns `422` with `{ "event_id", "status": "rejected", "message" }`. Missing/unreadable file → `400` with `{ "event_id", "status": "rejected", "message" }`. Unknown `checksum_algorithm` fails bean validation with `400` and a message listing accepted values (currently `SHA-256`).

Zip naming: `/tmp/client-portfolio-{yyyyMMdd'T'HHmmss'Z'}.zip` (UTC).  
JSON entries inside zip: `{client_id}.json`.

## Golden evals (harness)

The harness hosts live integration evals against ingest-api:

- `checksum_match` — valid zip + matching SHA-256 → expect `202 accepted`
- `checksum_mismatch` — valid zip + wrong SHA-256 → expect `422 rejected`
- `file_missing` — webhook for a non-existent `absolute_path` (no file written) → expect `400 rejected`
- `unsupported_checksum_algorithm` — webhook with `checksum_algorithm=MD5` → expect `400 rejected` listing accepted values

UI: landing page has **Start integration tests**, a live log stream (SSE `/evals/run`), and a pass/failed/skipped dashboard.

## Portfolio schema

- DDL: `postgres/init/01_schema.sql` (applied on first Postgres volume init).
- Human-readable review doc: [README.md](README.md) § Portfolio database schema.
- Versioning: append-only `"in"` / `"out"`; current `"out" = 9999-12-31 23:59:59+00`; never DELETE; only `"out"` is updated on close.
- Referential integrity: deferred constraint triggers (no declarative FKs / no `*_key` tables). Parent must have a **current** row at COMMIT; insert order inside the transaction does not matter.
- CQRS read views / mviews: TBD.

## Repo layout

```
farther-be/
  AGENTS.md
  README.md
  docker-compose.yml
  postgres/init/
  keycloak/realm-export.json
  harness/
  ingest-api/
```

## Quality gates

- Unit test coverage **≥ 80%** for `harness` and `ingest-api`.

## Out of scope (later)

Zip unzip + ETL into `portfolio.*`, CQRS read views, removed-holding policy, idempotent ingest orchestration.
