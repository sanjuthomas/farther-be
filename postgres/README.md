# Postgres

One Postgres 16 database **`farther`** (host port **5433**) holds two schemas:

| Schema | Purpose | Init |
|---|---|---|
| `portfolio` | Versioned user book | [`init/01_schema.sql`](init/01_schema.sql) |
| `ops` | Webhooks, `feed_file` outbox, payload checksums, DLQ | same file |

Credentials: `farther` / `farther`.

Local compose keeps Postgres on **tmpfs** (no named data volume), so `docker compose down` / recreate re-runs [`init/`](init/) and you always get a clean schema. Prefer `docker compose down -v` before `up` so any older named volumes from prior setups are removed too.

Connect:

```bash
docker compose up -d postgres
psql postgresql://farther:farther@localhost:5433/farther -c '\dn'
psql postgresql://farther:farther@localhost:5433/farther -c '\dt portfolio.*'
psql postgresql://farther:farther@localhost:5433/farther -c '\dt ops.*'
```

### DDL policy

Schema DDL is **CREATE-only** under [`init/`](init/). There is no `migrations/` ALTER trail. One script drops both schemas and recreates them.

- First boot / every fresh container: Docker entrypoint runs `init/` on empty data (compose uses tmpfs for local Postgres).
- Schema change while the DB is already up: edit [`01_schema.sql`](init/01_schema.sql), then re-apply (destructive — wipes portfolio + ops data):

```bash
docker compose exec -T postgres psql -U farther -d farther -v ON_ERROR_STOP=1 \
  < postgres/init/01_schema.sql
```

Or wipe the whole volume: `docker compose down -v && docker compose up -d postgres`.

---

## Ops schema (`ops`)

- **`ops.webhook_event`** — persisted only after checksum verification succeeds. Status enum: `ACCEPTED` → `PROCESSING` → `PROCESSED`, or terminal `FAILED` after unzip exhaustion. Columns include `owner`, `claimed_at`, `attempt_count`, `last_error`.
- **`ops.feed_file`** — one row per extracted client JSON (ETL outbox coordinates). Unique on `(zip_file_name, file_name)` (`ON CONFLICT DO NOTHING` on retry). `processed_at` NULL until ETL loads successfully, durable-DLQs, or skips as a duplicate payload checksum. `terminal_outcome` records why (`loaded` / `duplicate_payload` / `poison` / …); `payload_checksum` set when known. `attempt_count` / `last_error` track across-poll transient failures; exhausted → `TRANSIENT_EXHAUSTED` DLQ (ops may requeue).
- **`ops.feed_payload_applied`** — content-addressed ETL idempotency. PK is SHA-256 of the staged client JSON bytes. Inserted in the same TX as the portfolio load; a duplicate checksum means “already applied” → mark the outbox row processed, do not DLQ.
- **`ops.feed_dlq`** — Dead letters for ETL poison / exhausted unknown failures and stager `STAGING_FAILED`. Stores client JSON payload when readable, `error_code`, and detail. ETL outbox rows get `processed_at` only after a successful DLQ insert (or successful load) in the same TX.

`ingest-api`, `stager`, and `etl` all use **`farther`**.

---

## Portfolio schema (`portfolio`)

DDL: [`init/01_schema.sql`](init/01_schema.sql) (portfolio section). Applied automatically on first Postgres container init.

### Design choices

| Topic | Decision |
|---|---|
| Vocabulary | **client** (not party) — matches feed `client_id` |
| Entities | `advisor`, `client`, `account`, `security`, `holding` |
| History | Advisor/client/security: SCD2 **`in`/`out`**. Account/holding: **`as_of_date` + `version_number`** (no `"out"`). **Never DELETE.** |
| Current row | SCD2: `"out" = CURRENT_OUT`. Account/holding: latest `version_number` for the day |
| Feed time | Feed `last_updated` → column **`event_timestamp`** |
| Money | Custodian values are truth; store `quantity`, `price`, `market_value`, `cost_basis` as sent. Cash is a holding (`asset_class=CASH`, cusip `CASHUSD001`) |
| Currency | Assumed **USD** (no currency column yet) |
| `total_value` | Feed checksum only (not stored on `account`). ETL validates feed `total_value` ≈ `sum(holdings.market_value)` (±0.02). View column `account_total_value` is that sum; `cash_balance` is the CASH holding sum |
| `as_of_date` | On `account` and `holding`: UTC date of feed `last_updated` |
| Removed holdings | Absent from a day snapshot ⇒ no holding row for that `as_of_date` |
| CQRS | Write model = versioned tables. Read view: `portfolio.v_client_holding` — latest account/holding for `as_of_date`, joined on `holding.account_version_number = account.version_number` |
| Referential integrity | **No declarative FKs.** Deferred `CONSTRAINT TRIGGER`s at **COMMIT** |
| Client ↔ advisor | **Required on the client.** Feed `advisor_id` must be non-blank (`MISSING_FIELD` DLQ otherwise). `client.advisor_id` is `NOT NULL`; trigger `client_requires_current_advisor` needs a live advisor at COMMIT. Advisors may have zero current clients (reassignment does not close the old advisor). |

### Versioning mechanics

**SCD2 (advisor / client / security):**
1. **Create:** insert version `1` with `"in" = now`, `"out" = CURRENT_OUT`.
2. **Change:** `UPDATE` current `"out" = now`, then `INSERT` next version with open `CURRENT_OUT`.
3. **Read current:** `WHERE "out" = CURRENT_OUT`.

**Day-scoped (account / holding):**
1. **Create / correct:** `INSERT` next `version_number` for that `as_of_date` (no `"out"`).
2. **Same-day correction:** bump `version_number`; view takes latest.
3. **Remove holding for a day:** omit from snapshot.
4. **Read for day D:** `DISTINCT ON (…) WHERE as_of_date = D ORDER BY … version_number DESC`.

Uniques: account `(account_id, as_of_date, version_number DESC)`; holding `(account_id, security_id, as_of_date, version_number DESC)`. Securities also have partial unique `(cusip, ticker) WHERE out = CURRENT_OUT`.

### Referential integrity (deferred triggers)

Checked at **COMMIT** (insert order inside the transaction does not matter):

| Trigger | Child | Requires current parent |
|---|---|---|
| `client_requires_current_advisor` | `client.advisor_id` | `advisor` |
| `account_requires_current_client` | `account.client_id` | `client` |
| `holding_requires_account_for_day` | `holding.(account_id, as_of_date, account_version_number)` | `account` same day + version |
| `holding_requires_current_security` | `holding.security_id` | `security` |

**Asymmetry:** a client cannot exist without a current advisor (feed + schema). An advisor **can** exist without any current client—ETL never closes advisors on reassignment.

### ER diagram

Surrogate `id` is the version-row PK. Business keys are plain columns. Edges are logical relationships enforced by deferred triggers against **current** parents. `v_client_holding` is the CQRS read view (not a table).

```mermaid
erDiagram
    advisor {
        bigint id PK
        text advisor_id
        int version_number
        timestamptz event_timestamp
        timestamptz in
        timestamptz out
    }

    client {
        bigint id PK
        text client_id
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
        text account_id
        text client_id
        int version_number
        text account_type
        text custodian
        date opened_date
        account_status status
        date as_of_date
        timestamptz event_timestamp
        timestamptz in
    }

    security {
        bigint id PK
        bigint security_id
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
        date as_of_date
        int account_version_number
        int version_number
        numeric quantity
        numeric cost_basis
        numeric market_value
        numeric price
        timestamptz event_timestamp
        timestamptz in
    }

    v_client_holding {
        text client_id
        text first_name
        text last_name
        text email
        text advisor_id
        date as_of_date
        text account_id
        text account_type
        text custodian
        account_status account_status
        numeric cash_balance
        numeric account_total_value
        int account_version
        bigint security_id
        numeric quantity
        numeric price
        numeric market_value
        numeric cost_basis
        int holding_version
        timestamptz event_timestamp
        text ticker
        text cusip
        text security_description
        text asset_class
    }

    advisor ||--o{ client : "advisor_id (trigger)"
    client ||--o{ account : "client_id (trigger)"
    account ||--o{ holding : "account_id + as_of_date + account_version_number"
    security ||--o{ holding : "security_id (trigger)"
    client ||--o{ v_client_holding : "PIT at account.in"
    account ||--o{ v_client_holding : "latest version per as_of_date"
    holding ||--o{ v_client_holding : "latest + account_version_number"
    security ||--o{ v_client_holding : "PIT at account.in"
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
| `advisor_id` | text | **Required** (`NOT NULL`). Must reference a **current** advisor at commit. Missing/blank on the feed → ETL `MISSING_FIELD` DLQ (no row written) |
| `event_timestamp` | timestamptz | Feed `last_updated` |
| `in` / `out` | timestamptz | |

#### `portfolio.account`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `account_id` | text | Business key from feed |
| `client_id` | text | Must reference a **current** client at commit |
| `version_number` | int | Per `(account_id, as_of_date)` |
| `account_type` | text | e.g. `INDIVIDUAL`, `ROTH_IRA` |
| `custodian` | text | |
| `opened_date` | date | |
| `status` | `portfolio.account_status` | `ACTIVE` / `PENDING` / `UPDATING` / `INACTIVE` / `SUSPENDED` / `CLOSED` |
| `as_of_date` | date | UTC date of feed `last_updated` |
| `event_timestamp` | timestamptz | Full feed `last_updated` |
| `in` | timestamptz | When this version was written |

Cash and account total are **not** stored on `account`. Cash is a holding (`asset_class=CASH`, cusip `CASHUSD001`); `v_client_holding.cash_balance` / `account_total_value` are computed.

#### `portfolio.security`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `security_id` | bigint | Stable id; `nextval('portfolio.security_id_seq')` for new securities |
| `version_number` | int | |
| `ticker` | text | Indexed |
| `cusip` | text | Indexed; current uniqueness is **`(cusip, ticker)`** (partial unique where `"out" = CURRENT_OUT`) |
| `description` | text | From feed |
| `asset_class` | text | e.g. `US_EQUITY` |
| `event_timestamp` | timestamptz | |
| `in` / `out` | timestamptz | |

ETL resolve: match current row by **(cusip, ticker)**; else allocate new `security_id` + version 1. Neither attribute changes via the portfolio feed in this demo.

#### `portfolio.holding`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial | Version-row PK |
| `account_id` | text | Business account id |
| `security_id` | bigint | Must reference a **current** security at commit |
| `as_of_date` | date | Same business day as the account snapshot |
| `account_version_number` | int | Ties this holding to `account.version_number` for that day (view join; RI) |
| `version_number` | int | Unique with `(account_id, security_id, as_of_date)` |
| `quantity` | numeric(28,8) | Feed |
| `cost_basis` | numeric(20,4) | Feed (USD) |
| `market_value` | numeric(20,4) | Feed (USD) — authoritative |
| `price` | numeric(20,8) | Feed (USD) |
| `event_timestamp` | timestamptz | |
| `in` | timestamptz | When this version was written |

Business key for a position: `(account_id, security_id)` within a day.

### Read view

#### `portfolio.v_client_holding`

CQRS read model over the write tables (DDL in [`init/01_schema.sql`](init/01_schema.sql)). One row per holding on the latest account/holding version for that `as_of_date`, joined on `holding.account_version_number = account.version_number`. Client and security are point-in-time at `account.in`. App filter: `WHERE client_id = ? AND as_of_date = ?` (Portfolio UI).

Accounts with **no holdings** (e.g. empty/closed with nothing left) do not appear — the view inner-joins holdings.

| Column | Type | Notes |
|---|---|---|
| `client_id` | text | From `client` (PIT at `account.in`) |
| `first_name`, `last_name`, `email` | text | Client PII at that point in time |
| `advisor_id` | text | Client’s advisor at that point in time |
| `as_of_date` | date | Feed day |
| `account_id` | text | |
| `account_type`, `custodian` | text | Latest account version for the day |
| `account_status` | `portfolio.account_status` | Renamed from `account.status` |
| `cash_balance` | numeric | `sum(market_value)` of holdings with `asset_class = CASH` for that account version |
| `account_total_value` | numeric | `sum(market_value)` of all holdings for that account version |
| `account_version` | int | Latest `account.version_number` for `(account_id, as_of_date)` |
| `security_id` | bigint | |
| `quantity`, `price`, `market_value`, `cost_basis` | numeric | Latest holding version for that day + account version |
| `holding_version` | int | Latest `holding.version_number` |
| `event_timestamp` | timestamptz | From the holding row |
| `ticker`, `cusip`, `asset_class` | text | Security PIT at `account.in` |
| `security_description` | text | Renamed from `security.description` |

### Example feed → tables

Feed client `CLT-29481` with accounts `ACC-10042` / `ACC-10043`, holdings in `VTI` / `BND` / …, advisor `ADV-0052`:

1. In one transaction, insert (any order) current versions of `advisor`, `client`, `account`, `security`, `holding`.
2. At commit, deferred triggers verify current parents exist.
3. ETL checks: for each account, `feed.total_value` vs `sum(market_value)` of holdings in that feed payload (cash included as a holding).
