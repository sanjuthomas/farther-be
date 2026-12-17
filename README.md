# farther-be

Screencast[https://www.youtube.com/watch?v=58kJJlOUJRQ]

Wealth-management **client portfolio feed pipeline**: Keycloak-secured webhook ingest → stager (unzip + unprocessed `ops.feed_file` outbox) → ETL claims and loads into a versioned Postgres write model, plus a test harness, ops console, and portfolio read UI.

Design rationale (no dual writes, DLQ, versioning, fan-out, CQRS, …): **[architecture/DESIGN_DECISIONS.md](architecture/DESIGN_DECISIONS.md)**. Schema design (entities, versioning, RI, ER diagram): **[postgres/README.md](postgres/README.md)**.

Conceptual scale-out variants (not what compose runs today): **[architecture/](architecture/)** — [Kafka + CDC (on-prem)](architecture/fan-out-kafka-on-prem.md), [AWS native](architecture/fan-out-aws-native.md), [multi-custodian isolation](architecture/multi-custodian-scale-out.md). Adversarial architecture review: **[architecture/adversarial-review.md](architecture/adversarial-review.md)**.

## End-to-end data flow

```mermaid
flowchart LR
  Harness[Test harness] -->|write zip| Landing[Landing Zone]
  Harness -->|notify| Ingest[Ingest]
  Ingest -->|ACCEPTED event| Event[Webhook event]
  Event -->|claim| Stager[Stager]
  Landing -->|read zip| Stager
  Stager -->|unzip| Outbox[Outbox]
  Outbox --> ETL[ETL]
  ETL --> Book[Portfolio book]
  Book --> Read[Portfolio UI]
```

Test harness writes a zip to the landing zone and notifies ingest → ingest verifies the zip and records an accepted webhook event (it does not call stager) → stager claims the event, reads the zip from landing, and writes outbox rows → ETL loads a versioned portfolio book → Portfolio UI reads it.

Detailed diagram (ports, volumes, tables): **[architecture/data-flow.md](architecture/data-flow.md)**.

## Quick start

Requires **Docker Desktop** (or Engine + Compose). Copy and paste:

```bash
cd /tmp
rm -rf farther-be
git clone https://github.com/sanjuthomas/farther-be.git
cd farther-be
mkdir -p .farther-feed/landing .farther-feed/staging
docker compose down -v
docker compose up --build --scale stager=2 --scale etl=4
```

`down -v` clears leftover containers/volumes; Postgres data is ephemeral (tmpfs), so each start re-applies `postgres/init` for a clean `portfolio` + `ops` schema. Feed dirs are under `./.farther-feed/` (override with `FEED_LANDING_HOST_PATH` / `FEED_STAGING_HOST_PATH`).

When healthy, open **http://localhost:8081** (login `admin` / `admin`).

| URL / host | Service | User interface |
|---|---|---|
| http://localhost:8081 | Harness | **Yes** — login `admin` / `admin` |
| http://localhost:8085 | Ops Console | **Yes** — login `admin` / `admin` |
| http://localhost:8095 | Portfolio UI | **Yes** — login `admin` / `admin` (client + as-of date → holdings) |
| http://localhost:8083 | Keycloak | **Yes** — app user `admin` / `admin` (realm role `admin`); Keycloak admin console also on this port |
| http://localhost:8080/actuator/health | ingest-api | No |
| http://localhost:8090–8091/actuator/health | stager (×2) | No |
| http://localhost:8086–8089/actuator/health | etl (×4) | No |
| `localhost:5433` | Postgres (`farther`: portfolio + ops) | No — CLI: `farther` / `farther` |

Bind mounts: host `./.farther-feed/landing` and `./.farther-feed/staging` (relative to the compose file / repo root). Override with `FEED_LANDING_HOST_PATH` / `FEED_STAGING_HOST_PATH`. Postgres is tmpfs-backed for a clean schema on every fresh start.

## Deep dive

| Area | Stack | Docs |
|---|---|---|
| Postgres (portfolio + ops schemas) | PostgreSQL 16 | [postgres/README.md](postgres/README.md) (schema design + ER) |
| Keycloak | OIDC / JWT | [keycloak/README.md](keycloak/README.md) |
| Harness | Python FastAPI | [harness/README.md](harness/README.md) |
| Ops Console | Hono + React | [ops-console/README.md](ops-console/README.md) |
| Portfolio UI | Hono + React | [portfolio-ui/README.md](portfolio-ui/README.md) |
| ingest-api | Spring Boot 4.1 | [ingest-api/README.md](ingest-api/README.md) |
| stager | Spring Boot 4.1 (×2) | [stager/README.md](stager/README.md) |
| etl | Spring Boot 4.1 (×4) | [etl/README.md](etl/README.md) |
| Agent / contributor notes | — | [AGENTS.md](AGENTS.md) |

## Local tests

```bash
cd ingest-api && mvn verify
cd stager && mvn verify
cd etl && mvn verify

cd harness && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pytest

cd ops-console && npm test
cd portfolio-ui && npm test
```

Coverage gate: **≥ 80%** (enforced in CI — see [`.github/workflows/`](.github/workflows/)).
