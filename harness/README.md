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
6. **Headless golden evals (CI)** — `python -m app.evals.cli --section all` inside the harness container (Keycloak password grant; no browser)
7. **Load test** — one N-client zip; times stager + portfolio stages
8. **Stress tests** — N zips × M clients; webhooks ~100 ms apart
9. **Dependency health** — probes Keycloak, ingest, stager (2/2), etl (4/4), ops-console, portfolio-ui, SLO dashboard (Grafana), farther Postgres

Case catalog: [AGENTS.md](../AGENTS.md) (Harness section) and [EVAL_TODO.md](EVAL_TODO.md). Bind mount: `FEED_LANDING_HOST_PATH` (default `./.farther-feed/landing` relative to the compose file).

## Local tests

```bash
cd harness
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest   # coverage gate ≥ 80%
```

Headless golden suites against a running compose stack (same as CI):

```bash
python -m app.evals.cli --section all --fail-on-skip
# or: --section integration | --section dlq
```

CI: [`.github/workflows/harness.yml`](../.github/workflows/harness.yml) (unit) and [`.github/workflows/golden-evals.yml`](../.github/workflows/golden-evals.yml) (compose + both suites).
