# Postgres

Two databases share one Postgres 16 instance (host port **5433**).

| Database | Purpose | Credentials | Init |
|---|---|---|---|
| `farther` | Portfolio user data (`portfolio.*`) | `farther` / `farther` | [`init/01_schema.sql`](init/01_schema.sql) |
| `farther_ops` | Ops / ingest tracking (`ops.*`) | `farther` / `farther` | [`init/00_create_ops_db.sql`](init/00_create_ops_db.sql) + [`init/02_ops_schema.sh`](init/02_ops_schema.sh) |

Connect:

```bash
docker compose up -d postgres
psql postgresql://farther:farther@localhost:5433/farther -c '\dt portfolio.*'
psql postgresql://farther:farther@localhost:5433/farther_ops -c '\dt ops.*'
```

### DDL policy

Schema DDL is **CREATE-only** under [`init/`](init/). There is no `migrations/` ALTER trail.

- First boot: Docker entrypoint runs `init/` once on an empty data volume.
- Schema change: edit the CREATE scripts, then re-apply (destructive — wipes that schema’s data):

```bash
# portfolio (farther)
docker compose exec -T postgres psql -U farther -d farther -v ON_ERROR_STOP=1 \
  < postgres/init/01_schema.sql

# ops (farther_ops) — script connects to farther_ops itself
docker compose exec -T -e POSTGRES_USER=farther postgres \
  bash /docker-entrypoint-initdb.d/02_ops_schema.sh
```

Or wipe the whole volume: `docker compose down -v && docker compose up -d postgres`.

Each init script starts with `DROP SCHEMA IF EXISTS … CASCADE` then recreates types, tables, indexes, triggers, and views.

---

## Ops schema (`farther_ops`)

- **`ops.webhook_event`** — persisted only after checksum verification succeeds. Status enum: `ACCEPTED` → `PROCESSING` → `PROCESSED`, or terminal `FAILED` after unzip exhaustion. Columns include `owner`, `claimed_at`, `attempt_count`, `last_error`.
- **`ops.feed_file`** — one row per extracted client JSON (coordinates for Kafka). Unique on `(zip_file_name, file_name)` (`ON CONFLICT DO NOTHING` on retry). `published_at` NULL until stager produces to Kafka.
- **`ops.feed_dlq`** — ETL dead letters (poison or exhausted unknown). Stores client JSON payload when readable, `error_code`, and detail. Kafka offset advances only after a successful insert.

`ingest-api` and `stager` use **`farther_ops`**. `etl` uses **`farther`**.

---

## Portfolio database schema (`farther` / `portfolio`)

DDL: [`init/01_schema.sql`](init/01_schema.sql). Applied automatically on first Postgres container init.

### Design choices

| Topic | Decision |
|---|---|
| Vocabulary | **client** (not party) — matches feed `client_id` |
| Entities | `advisor`, `client`, `account`, `security`, `holding` |
| History | Append-only **`in` / `out`** versioning. **Never DELETE.** Closing a version updates **only** `"out"`, then inserts the next row. |
| Current row | `"out" = timestamptz '9999-12-31 23:59:59+00'` (`CURRENT_OUT`) |
| Feed time | Feed `last_updated` → column **`event_timestamp`** |
| Money | Custodian values are truth; store `quantity`, `price`, `market_value`, `cost_basis` as sent. Cash is a holding (`asset_class=CASH`, cusip `CASHUSD001`) |
| Currency | Assumed **USD** (no currency column yet) |
| `total_value` | Feed checksum only (not stored on `account`). ETL validates feed `total_value` ≈ `sum(holdings.market_value)` (±0.02). View column `account_total_value` is that sum; `cash_balance` is the CASH holding sum |
| `as_of_date` | On `account`: UTC date of feed `last_updated` |
| Removed holdings | Per account: feed list is a full snapshot — ETL closes current holdings whose security is absent from the feed (no replacement row) |
| CQRS | Write model = versioned tables. Read view: `portfolio.v_client_holding` — point-in-time at `account.in` (filter `client_id` + `as_of_date`) |
| Referential integrity | **No declarative FKs.** Deferred `CONSTRAINT TRIGGER`s require a **current** parent at **COMMIT** |

### Versioning mechanics

1. **Create:** insert version `1` with `"in" = now`, `"out" = CURRENT_OUT`.
2. **Change:** in one transaction, `UPDATE` current row setting `"out" = now`, then `INSERT` next `version_number` with open `CURRENT_OUT`.
3. **Remove (holding):** when a security disappears from an account’s feed snapshot, `UPDATE` current holding `"out" = now` only — no next version.
4. **Read current:** `WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'`.

Uniques per versioned table: `(business_key…, version_number)` and `(business_key…, out)` (the latter also enforces at most one current row via `CURRENT_OUT`). Securities additionally have a partial unique on `(cusip, ticker) WHERE out = CURRENT_OUT`. New securities allocate `security_id` from `portfolio.security_id_seq`.

### Referential integrity (deferred triggers)

Checked at **COMMIT** (insert order inside the transaction does not matter):

| Trigger | Child | Requires current parent |
|---|---|---|
| `client_requires_current_advisor` | `client.advisor_id` | `advisor` |
| `account_requires_current_client` | `account.client_id` | `client` |
| `holding_requires_current_account` | `holding.account_id` | `account` |
| `holding_requires_current_security` | `holding.security_id` | `security` |

### ER diagram

Surrogate `id` is the version-row PK. Business keys are plain columns. Edges are logical relationships enforced by deferred triggers against **current** parents.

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
        account_status status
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

### Tables

#### `portfolio.advisor`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `advisor_id` | text | Business key from feed |
| `version_number` | int | Starts at 1 |
| `event_timestamp` | timestamptz | From feed / ingest clock |
| `in` / `out` | timestamptz | Validity window |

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
| `status` | `portfolio.account_status` | `ACTIVE` / `PENDING` / `UPDATING` / `INACTIVE` / `SUSPENDED` / `CLOSED` |
| `as_of_date` | date | UTC date of feed `last_updated` |
| `event_timestamp` | timestamptz | Full feed `last_updated` |
| `in` / `out` | timestamptz | |

Cash and account total are **not** stored on `account`. Cash is a holding (`asset_class=CASH`, cusip `CASHUSD001`); `v_client_holding.cash_balance` / `account_total_value` are computed.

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

ETL resolve: match current row by **(cusip, ticker)**; else allocate new `security_id` + version 1. Neither attribute changes via the portfolio feed in this demo.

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
3. ETL checks: for each account, `feed.total_value` vs `sum(market_value)` of holdings in that feed payload (cash included as a holding).
