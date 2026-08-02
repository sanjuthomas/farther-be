# farther-be

Client-portfolio feed ingest path for a wealth-management platform: harness generates a zip, `ingest-api` receives a JWT-secured webhook (Keycloak), and Postgres stores a versioned portfolio write model.

## Quick start

```bash
docker compose up --build
```

| URL / host | Service |
|---|---|
| http://localhost:8081 | Harness UI |
| http://localhost:8080/actuator/health | ingest-api health |
| http://localhost:8090/actuator/health (also `:8091`) | stager health (2 replicas) |
| http://localhost:8083 | Keycloak |
| http://localhost:8084 | Kafka Connect (JDBC Source) REST API |
| http://localhost:8085 | Ops Console (arrival / staging / Kafka lag) |
| http://localhost:8086/actuator/health | etl health |
| `localhost:9092` | Kafka (KRaft) |
| `localhost:5433` | Postgres — user data db `farther`, ops db `farther_ops` (`farther` / `farther`) |

**Login:** `admin` / `admin` (realm role `admin`)

Flow: login → enter `N` → harness writes `/farther-feed/landing/client-portfolio-{UTC}.zip` (host: `~/work/farther-feed/landing`) → POSTs webhook to ingest-api with absolute path + SHA-256 checksum → on match, ingest-api persists the webhook to **`farther_ops`** (`ACCEPTED`), then returns `202 accepted` → **stager** claims one `ACCEPTED` row, unzips to `/farther-feed/staging/{zip-file-name}/` (entry names unchanged), writes one `ops.feed_file` row per file (unique `zip_file_name` + `file_name`), marks `PROCESSED` → JDBC Source publishes coordinates to Kafka topic **`portfolio`** → **etl** reads the staging JSON and writes versioned advisor/client/account/security/holding rows into **`farther.portfolio.*`** (one file = one transaction).

Harness **Start integration tests** includes `pipeline_e2e`, which exercises that full path and prints `E2E duration: …s` on the live log once portfolio rows appear.

Bind mounts: `FEED_LANDING_HOST_PATH` (zips), `FEED_STAGING_HOST_PATH` (extracted trees).

### Databases

| Database | Purpose | Init |
|---|---|---|
| `farther` | Portfolio user data (`portfolio.*`) | `postgres/init/01_schema.sql` |
| `farther_ops` | Ops / ingest tracking (`ops.*`) | `postgres/init/00_create_ops_db.sql` + `02_ops_schema.sh` |

`ops.webhook_event` stores the webhook payload and denormalized feed fields **only after checksum verification succeeds**. Persistence completes before the API returns accepted; failures to write do not return `202`. Row `status` is enum `ops.webhook_event_status`: `ACCEPTED` → `PROCESSING` → `PROCESSED`.

`ops.feed_file` stores extract coordinates (one row per unzipped file). Distinct on `(zip_file_name, file_name)` so retries do not create duplicates.

### Kafka / JDBC Source

| Piece | Role |
|---|---|
| `kafka` | Apache Kafka 3.8 (KRaft, no ZooKeeper) |
| `kafka-connect` | Confluent Connect + JDBC (`kafka/connect/Dockerfile`) |
| `kafka-connect-init` | Registers `feed-file-connector` on startup |

- Connector config: [`kafka/connectors/feed-file.json`](kafka/connectors/feed-file.json)
- Source: polls `farther_ops.ops.feed_file` (`mode=incrementing` on `id`)
- Topic: `portfolio` (**4 partitions**)
- Message key: `client_id` (ValueToKey SMT) — same client → same partition
- Topic ensured at startup by `kafka-init` (`kafka/create-portfolio-topic.sh`)

```bash
# Connector status
curl -s http://localhost:8084/connectors/feed-file-connector/status | jq

# Peek topic (from kafka container)
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic portfolio \
  --from-beginning --max-messages 5
```

### Ops Console

TypeScript (Hono + React) UI at http://localhost:8085 — Keycloak login (`admin` / `admin`).

Tracks:

| Panel | Signals |
|---|---|
| Arrival | `ops.webhook_event` by status, queue age, recent receipts |
| Staging | `ops.feed_file` counts, active PROCESSING claims, recent files |
| Kafka | JDBC **publish lag** (`max(feed_file.id) − connector offset`), topic end offsets, consumer-group lag (`farther-etl`) |

### ETL (transform / load)

Spring Boot service (`etl/`, port **8086**, Lombok). Consumes topic `portfolio` (group `farther-etl`), opens the file at `absolute_path`, and loads the whole client portfolio in a single DB transaction against database **`farther`**.

Versioning (instruction-service style): current row has `"out" = 9999-12-31T23:59:59Z`; on reload, close current (`"out" = now`) and insert the next `version_number`. v1 always inserts a new version even when attributes are unchanged. Securities resolve by current CUSIP; new securities take `nextval('portfolio.security_id_seq')`.

```bash
# Overview JSON (with bearer token)
curl -s http://localhost:8085/api/overview -H "Authorization: Bearer $TOKEN" | jq

# Local dev (API :8085, Vite :5173)
cd ops-console && npm install && npm run dev
```

## Local tests

```bash
# ingest-api
cd ingest-api && mvn verify

# stager
cd stager && mvn verify

# etl
cd etl && mvn verify

# harness
cd harness && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest

# ops-console
cd ops-console && npm test
```

Coverage gate: **≥ 80%** for ingest-api, stager, etl, harness, and ops-console (server + UI).

See [AGENTS.md](AGENTS.md) for contracts and scope boundaries.

---

## Portfolio database schema (review)

DDL lives in [`postgres/init/01_schema.sql`](postgres/init/01_schema.sql) and is applied automatically on first Postgres container init (docker entrypoint). Schema name: **`portfolio`**.

### Design choices

| Topic | Decision |
|---|---|
| Vocabulary | **client** (not party) — matches feed `client_id` |
| Entities | `advisor`, `client`, `account`, `security`, `holding` |
| History | Append-only **`in` / `out`** versioning (same idea as instruction-service). **Never DELETE.** Closing a version updates **only** `"out"`, then inserts the next row. |
| Current row | `"out" = timestamptz '9999-12-31 23:59:59+00'` (`CURRENT_OUT`) |
| Feed time | Feed `last_updated` → column **`event_timestamp`** |
| Money | Custodian values are truth; store `quantity`, `price`, `market_value`, `cost_basis`, `cash_balance` as sent |
| Currency | Assumed **USD** (no currency column yet) |
| `total_value` | **Stored on `account`.** ETL still validates feed `total_value` ≈ `cash_balance + sum(holdings.market_value)`. Query day balances via `as_of_date` (UTC date of feed `last_updated`) |
| `as_of_date` | On `account`: calendar date of the opening-balance snapshot (`(last_updated AT TIME ZONE 'UTC')::date`). Prefer this name over `value_date` (settlement jargon) |
| Removed holdings | Deferred (no disappear / inactive rule yet) |
| CQRS | Write model = these tables. Read-optimized **view vs materialized view** TBD later |
| Referential integrity | **No declarative FKs.** Deferred `CONSTRAINT TRIGGER`s require a **current** parent (`out = CURRENT_OUT`) at **COMMIT** so ETL need not insert in dependency order |

### Versioning mechanics

1. **Create:** insert version `1` with `"in" = now`, `"out" = CURRENT_OUT`.
2. **Change:** in one transaction, `UPDATE` current row (`"out" = CURRENT_OUT`) setting `"out" = now`, then `INSERT` next `version_number` with open `CURRENT_OUT`.
3. **Read current (write-side):** `WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'`.

Uniques per versioned table:

- `(business_key…, version_number)`
- `(business_key…, out)` — at most one row per business key for a given `out` (includes one current row)
- Partial unique on business key `WHERE out = CURRENT_OUT`
- Btree on `"out"` for current-state view filters

New securities allocate `security_id` from `portfolio.security_id_seq` (reuse that id across later versions).

### Referential integrity (deferred triggers)

Checked at **COMMIT** (insert order inside the transaction does not matter):

| Trigger | Child | Requires current parent |
|---|---|---|
| `client_requires_current_advisor` | `client.advisor_id` | `advisor` |
| `account_requires_current_client` | `account.client_id` | `client` |
| `holding_requires_current_account` | `holding.account_id` | `account` |
| `holding_requires_current_security` | `holding.security_id` | `security` |

### ER diagram

Surrogate `id` is the version-row PK. Business keys are plain columns (not DB FKs). Edges are logical relationships enforced by deferred triggers against **current** parents.

```mermaid
erDiagram
    advisor {
        bigint id PK
        text advisor_id UK
        int version_number
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    client {
        bigint id PK
        text client_id UK
        int version_number
        text first_name
        text last_name
        text email
        text advisor_id
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    account {
        bigint id PK
        text account_id UK
        text client_id
        int version_number
        text account_type
        text custodian
        date opened_date
        text status
        numeric cash_balance
        numeric total_value
        date as_of_date
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    security {
        bigint id PK
        bigint security_id UK
        int version_number
        text ticker
        text cusip
        text description
        text asset_class
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    holding {
        bigint id PK
        text account_id
        bigint security_id
        int version_number
        numeric quantity
        numeric cost_basis
        numeric market_value
        numeric price
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    advisor ||--o{ client : "advisor_id (trigger)"
    client ||--o{ account : "client_id (trigger)"
    account ||--o{ holding : "account_id (trigger)"
    security ||--o{ holding : "security_id (trigger)"
```

| Logical relationship | Enforced by |
|---|---|
| `client.advisor_id` → current `advisor.advisor_id` | deferred constraint trigger |
| `account.client_id` → current `client.client_id` | deferred constraint trigger |
| `holding.account_id` → current `account.account_id` | deferred constraint trigger |
| `holding.security_id` → current `security.security_id` | deferred constraint trigger |

### Tables

#### `portfolio.advisor`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `advisor_id` | text | Business key from feed |
| `version_number` | int | Starts at 1 |
| `event_timestamp` | timestamptz | From feed / ingest clock |
| `in` / `out` | timestamptz | Validity window |

Thin today; attributes may grow later.

#### `portfolio.client`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `client_id` | text | Business key from feed |
| `version_number` | int | |
| `first_name`, `last_name`, `email` | text | From feed |
| `advisor_id` | text | Must reference a **current** advisor at commit |
| `event_timestamp` | timestamptz | Feed `last_updated` |
| `in` / `out` | timestamptz | |

#### `portfolio.account`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `account_id` | text | Business key from feed |
| `client_id` | text | Must reference a **current** client at commit |
| `version_number` | int | |
| `account_type` | text | e.g. `INDIVIDUAL`, `ROTH_IRA` |
| `custodian` | text | |
| `opened_date` | date | |
| `status` | text | e.g. `ACTIVE` |
| `cash_balance` | numeric(20,4) | USD |
| `total_value` | numeric(20,4) | USD — custodian account total from feed |
| `as_of_date` | date | UTC date of feed `last_updated` (snapshot day) |
| `event_timestamp` | timestamptz | Full feed `last_updated` |
| `in` / `out` | timestamptz | |

Example: balance for an account on a day → `WHERE account_id = … AND as_of_date = DATE '2025-03-02'`.

#### `portfolio.security`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `security_id` | bigint | Stable id; `nextval('portfolio.security_id_seq')` for new securities |
| `version_number` | int | |
| `ticker` | text | Indexed |
| `cusip` | text | Indexed; **unique among current** rows |
| `description` | text | From feed |
| `asset_class` | text | e.g. `US_EQUITY` |
| `event_timestamp` | timestamptz | |
| `in` / `out` | timestamptz | |

ETL resolve: match current row by **cusip**, else allocate new `security_id` + version 1.

#### `portfolio.holding`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `account_id` | text | Must reference a **current** account at commit |
| `security_id` | bigint | Must reference a **current** security at commit |
| `version_number` | int | Unique with `(account_id, security_id)` |
| `quantity` | numeric(28,8) | Feed |
| `cost_basis` | numeric(20,4) | Feed (USD) |
| `market_value` | numeric(20,4) | Feed (USD) — authoritative |
| `price` | numeric(20,8) | Feed (USD) |
| `event_timestamp` | timestamptz | |
| `in` / `out` | timestamptz | |

Business key for a position: `(account_id, security_id)`.

### Example feed → tables

Feed client `CLT-29481` with accounts `ACC-10042` / `ACC-10043`, holdings in `VTI` / `BND` / …, advisor `ADV-0052`:

1. In one transaction, insert (any order) current versions of `advisor`, `client`, `account`, `security`, `holding`.
2. At commit, deferred triggers verify current parents exist.
3. ETL checks: for each account, `feed.total_value` vs `cash_balance + sum(market_value)` of holdings in that feed payload.

### Connect locally

```bash
docker compose up -d postgres
psql postgresql://farther:farther@localhost:5433/farther -c '\dt portfolio.*'
```

> **Note:** Postgres init scripts run only on an empty data volume. After changing DDL, either `docker compose down -v` (wipes DB) or apply a follow-up migration manually.
