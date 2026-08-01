# farther-be — Agent / Contributor Guide

## Purpose

Iteration 1 of a client portfolio feed ingest path for a wealth-management platform.

- A zip of per-client JSON files lands on disk.
- A webhook notifies `ingest-api`.
- No unzip, parse, or persistence yet.

## Services

| Service | Stack | Port | Role |
|---|---|---|---|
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

Response: `202 Accepted` with `{ "event_id", "status": "accepted" }`.

Zip naming: `/tmp/client-portfolio-{yyyyMMdd'T'HHmmss'Z'}.zip` (UTC).  
JSON entries inside zip: `{client_id}.json`.

## Repo layout

```
farther-be/
  AGENTS.md
  docker-compose.yml
  keycloak/realm-export.json
  harness/
  ingest-api/
```

## Quality gates

- Unit test coverage **≥ 80%** for `harness` and `ingest-api`.
- Do not add DB / unzip / business parse logic in iteration 1.

## Out of scope (later)

Database design, zip processing, schema validation, idempotent ingest orchestration.
