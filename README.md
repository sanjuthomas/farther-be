# farther-be

Wealth-management **client portfolio feed pipeline**: Keycloak-secured webhook ingest → stager (unzip + unprocessed `ops.feed_file` outbox) → ETL claims and loads into a versioned Postgres write model, plus a test harness, ops console, and portfolio read UI.

Design rationale (no dual writes, DLQ, versioning, fan-out, CQRS, …): **[architecture/DESIGN_DECISIONS.md](architecture/DESIGN_DECISIONS.md)**. Schema design (entities, versioning, RI, ER diagram): **[postgres/README.md](postgres/README.md)**.

Conceptual scale-out variants (not what compose runs today): **[architecture/](architecture/)** — [Kafka + CDC (on-prem)](architecture/fan-out-kafka-on-prem.md), [AWS native](architecture/fan-out-aws-native.md). Demo screenplay: **[architecture/DEMO_SCREENPLAY.md](architecture/DEMO_SCREENPLAY.md)**. Adversarial architecture review: **[architecture/adversarial-review.md](architecture/adversarial-review.md)**.

## End-to-end data flow

```mermaid
flowchart LR
  subgraph HarnessUI["Harness UI :8081"]
    H[Generate zip / evals / load / stress]
  end

  subgraph Landing["Landing volume"]
    Z["/farther-feed/landing/*.zip"]
  end

  subgraph Ingest["ingest-api :8080"]
    W[Webhook + checksum]
  end

  subgraph OpsDB["farther.ops"]
    WE[(ops.webhook_event)]
    FF[(ops.feed_file)]
    PA[(ops.feed_payload_applied)]
    DLQ[(ops.feed_dlq)]
  end

  subgraph StagerSvc["stager ×2 :8090–8091"]
    S[Claim · unzip · record]
  end

  subgraph Staging["Staging volume"]
    ST["/farther-feed/staging/{zip}/"]
  end

  subgraph EtlSvc["etl ×4 :8086–8089"]
    E[Claim outbox · parse · versioned load]
  end

  subgraph PortDB["farther.portfolio"]
    P[(portfolio.* write model)]
    V[["v_client_holding"]]
  end

  subgraph OpsUI["Ops Console :8085"]
    O[Arrival · Staging · Outbox · DLQ]
  end

  subgraph PortUI["Portfolio UI :8095"]
    U[Client · as-of date · Load]
  end

  H -->|write zip| Z
  H -->|POST webhook| W
  W -->|ACCEPTED| WE
  WE -->|claim| S
  Z -->|read zip| S
  S -->|extract| ST
  S -->|unprocessed coordinates| FF
  S -->|PROCESSED / FAILED| WE
  FF -->|SKIP LOCKED batch 50| E
  ST -->|read JSON| E
  E -->|SHA-256| PA
  E -->|processed_at / DLQ| FF
  E -->|poison / exhausted| DLQ
  E --> P
  P --> V
  O -.->|metrics| WE
  O -.->|metrics / lag| FF
  O -.->|DLQ / requeue| DLQ
  O -.->|counts| P
  U -->|query| V
```

**Happy path in words:** harness writes a zip and POSTs a webhook → ingest verifies SHA-256 (path must be under landing root) and inserts `ACCEPTED` (duplicate `event_id` + same path → idempotent `202`) → stager claims, re-verifies checksum, unzips, writes unprocessed `feed_file` rows, marks `PROCESSED` → etl claims outbox rows (`SKIP LOCKED`, batch 50 / lease 60s), records payload SHA-256 (duplicate → mark processed, no DLQ), loads versioned portfolio rows (per-account holdings are a full snapshot: positions absent from the feed are closed), and sets `processed_at` (or durable DLQ) → Portfolio UI reads `portfolio.v_client_holding` for a chosen client and as-of date. Ops Console surfaces arrival/staging/outbox lag and a DLQ page (repair/resubmit/requeue).

## Quick start

```bash
docker compose up --build
# Scaled workers (default in compose deploy / typical local):
#   docker compose up --build --scale stager=2 --scale etl=4
```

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

Bind mounts: `FEED_LANDING_HOST_PATH` (zips), `FEED_STAGING_HOST_PATH` (extracted trees).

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
