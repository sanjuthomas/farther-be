# farther-be

Wealth-management **client portfolio feed pipeline**: Keycloak-secured webhook ingest → stager → Kafka JDBC → ETL into a versioned Postgres write model, plus a test harness, ops console, and portfolio read UI.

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
| http://localhost:8084 | Kafka Connect REST | No |
| `localhost:9092` | Kafka (KRaft) | No |
| `localhost:5433` | Postgres (`farther` + `farther_ops`) | No — CLI: `farther` / `farther` |

Bind mounts: `FEED_LANDING_HOST_PATH` (zips), `FEED_STAGING_HOST_PATH` (extracted trees).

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

  subgraph OpsDB["Postgres farther_ops"]
    WE[(ops.webhook_event)]
    FF[(ops.feed_file)]
  end

  subgraph StagerSvc["stager ×2 :8090–8091"]
    S[Claim · unzip · record]
  end

  subgraph Staging["Staging volume"]
    ST["/farther-feed/staging/{zip}/"]
  end

  subgraph Connect["Kafka Connect :8084"]
    JC[JDBC Source]
  end

  subgraph Bus["Kafka"]
    T[["topic portfolio<br/>4 partitions"]]
  end

  subgraph EtlSvc["etl ×4 :8086–8089"]
    E[Parse · versioned load]
  end

  subgraph PortDB["Postgres farther"]
    P[(portfolio.* write model)]
    V[["v_client_holding"]]
  end

  subgraph IdP["Keycloak :8083"]
    K[OIDC / JWT]
  end

  subgraph OpsUI["Ops Console :8085"]
    O[Arrival · Staging · Lag]
  end

  subgraph PortUI["Portfolio UI :8095"]
    U[Client · as-of date · Load]
  end

  H -->|write zip| Z
  H -->|POST webhook + JWT| W
  K -.->|JWT| W
  K -.->|login| H
  K -.->|login| O
  K -.->|login| U
  W -->|ACCEPTED| WE
  WE -->|claim| S
  Z -->|read zip| S
  S -->|extract| ST
  S -->|coordinates| FF
  S -->|PROCESSED / FAILED| WE
  FF -->|poll incrementing id| JC
  JC --> T
  T -->|manual ack| E
  ST -->|read JSON| E
  E --> P
  P --> V
  O -.->|metrics| WE
  O -.->|metrics| FF
  O -.->|lag| JC
  O -.->|lag| T
  O -.->|counts| P
  U -->|query| V
```

**Happy path in words:** harness writes a zip and POSTs a webhook → ingest verifies SHA-256 and inserts `ACCEPTED` → stager claims, unzips, writes `feed_file` rows, marks `PROCESSED` → JDBC publishes coordinates to `portfolio` → etl loads versioned portfolio rows (per-account holdings are a full snapshot: absent positions are closed by updating `"out"` only) and acks the offset → Portfolio UI reads `portfolio.v_client_holding` for a chosen client and as-of date.

## Portfolio read UI

Not part of the ops console. After feeds have loaded:

1. Open http://localhost:8095 and sign in (`admin` / `admin`)
2. Pick a **client** and **as-of date**
3. Click **Load** to show holdings for that feed day

Read model: view `portfolio.v_client_holding` (denormalized account/holding/security/client rows aligned to each account snapshot window). Details: [portfolio-ui/README.md](portfolio-ui/README.md), [postgres/README.md](postgres/README.md).

## Deep dive

| Area | Stack | Docs |
|---|---|---|
| Postgres (portfolio + ops schemas) | PostgreSQL 16 | [postgres/README.md](postgres/README.md) |
| Kafka + JDBC Source | Kafka 3.8 KRaft, Connect JDBC | [kafka/README.md](kafka/README.md) |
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
