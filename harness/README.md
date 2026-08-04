# Harness

Python **FastAPI** test UI for generating feeds, driving the webhook, and running evals / load / stress.

| | |
|---|---|
| URL | http://localhost:8081 |
| Auth | Keycloak OIDC (Authorization Code + PKCE), client `harness` |
| Login | `admin` / `admin` |
| Stack | FastAPI + Jinja2 + httpx + pytest |

## What it does

1. **Generate zip** — N client JSON files → `/farther-feed/landing/...`
2. **Upload zip** — choose a local `.zip`, write it to landing, POST absolute path + SHA-256 to `ingest-api`
3. **Webhook** — POST absolute path + SHA-256 to `ingest-api` (also used by generate/upload)
4. **Integration tests** — golden evals over SSE (`/evals/run?section=integration`) — includes payload checksum skip, event_id idempotency, versioning, views, …
5. **DLQ tests** — poison-feed cases over SSE (`/evals/run?section=dlq`) that must write `ops.feed_dlq`
6. **Load test** — one N-client zip; times stager + portfolio stages
7. **Stress tests** — N zips × M clients; webhooks ~100 ms apart
8. **Dependency health** — probes Keycloak, ingest, stager (2/2), etl (4/4), ops-console, portfolio-ui, SLO dashboard (Grafana), farther Postgres

Case catalog: [AGENTS.md](../AGENTS.md) (Harness section) and [EVAL_TODO.md](EVAL_TODO.md). Bind mount: `FEED_LANDING_HOST_PATH` (default host path under `~/work/farther-feed/landing`).

## Local tests

```bash
cd harness
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest   # coverage gate ≥ 80%
```

CI: [`.github/workflows/harness.yml`](../.github/workflows/harness.yml).
