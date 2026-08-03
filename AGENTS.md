# farther-be — Agent / Contributor Guide

## Purpose

Client portfolio feed ingest path for a wealth-management platform.

- A zip of per-client JSON files lands on disk.
- A webhook notifies `ingest-api` (checksum verification, then ops persistence).
- Postgres: `farther` (portfolio user data) and `farther_ops` (ops / webhook tracking).
- Kafka topic `portfolio` carries feed-file coordinates; `etl` loads versioned rows into `portfolio.*`.

Architecture and design rationale: **[DESIGN_DECISIONS.md](DESIGN_DECISIONS.md)**.

## Services

| Service | Stack | Port | Role |
|---|---|---|---|
| `postgres` | PostgreSQL 16 | `5433` (host) → `5432` (container) | DBs `farther` (portfolio) + `farther_ops` (ops) |
| `kafka` | Apache Kafka 3.8 KRaft | `9092` | Event bus |
| `kafka-connect` | Confluent Connect + JDBC Source | `8084` → `8083` | Polls `ops.feed_file` |
| `kafka-connect-init` | curl | — | Registers `feed-file-connector` |
| `keycloak` | Keycloak | `8083` | IdP (realm `farther`) |
| `harness` | Python FastAPI + HTML | `8081` | Test UI: generate zip, call webhook |
| `ops-console` | TypeScript (Hono + React) | `8085` | Ops UI: arrival, staging, Kafka/JDBC lag |
| `portfolio-ui` | TypeScript (Hono + React) | `8095` | Portfolio read UI: client + as-of date → `v_client_holding` |
| `ingest-api` | Spring Boot 4.1.0 | `8080` | JWT webhook receiver; writes accepted webhooks to `farther_ops` |
| `stager` | Spring Boot 4.1.0 | `8090–8091` (×2, 1 CPU / 1GiB each) | Claims `ACCEPTED` webhooks, unzips to `/farther-feed/staging/{zip-name}/` |
| `etl` | Spring Boot 4.1.0 + Lombok | `8086–8089` (×4) | Consumes `portfolio`, parses staging JSON, versioned write to `farther.portfolio.*` (one file = one TX) |

Bring everything up with:

```bash
docker compose up --build
```

## Auth model

- **Harness UI:** OAuth2 / OIDC **Authorization Code + PKCE** against Keycloak (`harness` client).
- **Ops Console:** OAuth2 / OIDC **Authorization Code + PKCE** (`ops-console` client, http://localhost:8085). API is a JWT resource server; realm role `admin` required. Browser silently refreshes access tokens via `refresh_token` when near expiry (~30s skew); concurrent polls share one in-flight refresh.
- **Portfolio UI:** OAuth2 / OIDC **Authorization Code + PKCE** (`portfolio-ui` client, http://localhost:8095). Same JWT/`admin` role gate and silent token refresh as ops-console.
- **ingest-api:** OAuth2 **Resource Server** (JWT). Only realm role `admin` may `POST` the webhook.
- Dev user: `admin` / `admin` (realm role `admin`).
- Direct access (password) grant is enabled on the `harness` client for local smoke/automation only (not on `ops-console` / `portfolio-ui`).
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

`ingest-api` reads the file at `absolute_path`, recomputes the checksum with the provided algorithm, and compares it to the harness checksum. On mismatch it returns `422` with `{ "event_id", "status": "rejected", "message" }` and does **not** write to the ops DB. Missing/unreadable file → `400` with `{ "event_id", "status": "rejected", "message" }`. Unknown `checksum_algorithm` fails bean validation with `400` and a message listing accepted values (currently `SHA-256`). Duplicate `absolute_path` (unique on `ops.webhook_event`) → `400 rejected` with a message that the feed path is already registered.

On checksum match: persist the full webhook payload to `farther_ops.ops.webhook_event` (DB status `ACCEPTED`), then return `202`. If persistence fails, the caller does not get accepted. Later lifecycle values: `PROCESSING`, `PROCESSED` (`ops.webhook_event_status` enum).

Zip naming: `/farther-feed/landing/client-portfolio-{yyyyMMdd'T'HHmmss'Z'}.zip` (UTC).  
Host dir (default): `/Users/sanjuthomas/work/farther-feed/landing` → mounted in harness + ingest-api as `/farther-feed/landing` (`FEED_LANDING_HOST_PATH` overrides the host side).  
JSON entries inside zip: `{client_id}.json`.

## Golden evals (harness)

The harness hosts live integration evals. Each case has one or more **labels** (e.g. `ingest`, `view`, `immutable`, `dlq`) shown as chips in the UI; click a label to filter the list (OR across selected labels). `section` still partitions **Integration** vs **DLQ** run suites.

- `checksum_match` — valid zip + matching SHA-256 → expect `202 accepted`
- `checksum_mismatch` — valid zip + wrong SHA-256 → expect `422 rejected`
- `file_missing` — webhook for a non-existent `absolute_path` (no file written) → expect `400 rejected`
- `unsupported_checksum_algorithm` — webhook with `checksum_algorithm=MD5` → expect `400 rejected` listing accepted values
- `blank_event_id` — webhook with empty `event_id` → expect `400 rejected`
- `duplicate_absolute_path` — accept once, then re-POST same `absolute_path` → expect `400 rejected` (already registered)
- `poison_pill_zip` — zip-slip archive accepted by ingest → stager unzip fails 3× → terminal `FAILED` (no `feed_file`, vendor must send a new file)
- `stager_e2e` — zip → webhook → poll `farther_ops` until webhook `PROCESSED` + `feed_file` rows
- `pipeline_e2e` — zip → webhook → stager → poll `farther.portfolio.*` until current advisor/client/account/holding/security rows appear; live log includes end-to-end duration
- `multi_client_pipeline` — zip with N=3 unique clients → webhook → stager → portfolio for the whole run
- `entity_version_bump` — load same advisor/client/account/security/holding IDs twice via distinct zips → each entity current `version_number` is 2 with a closed prior version
- `holding_snapshot` — one account: seed A,B → qty change A,B (close `out` + insert next version) → add C → soft-delete to A only → sell all → re-add A,B; assert current CUSIP set + holding versions each step
- `holding_alternating` — day1 A,B → day2 A only → day3 B only (swap/re-open) → day4 A,B; assert closes + re-opens across days
- `client_profile_change` — same `client_id` reloaded with new last name + email; current client row matches and `version_number` ≥ 2
- `client_advisor_change` — same `client_id`, new `advisor_id`; current client points at new advisor; both advisors keep a current row
- `malformed_json_no_partial_write` — truncated JSON → `ops.feed_dlq` (`MALFORMED_JSON`); seeded portfolio rows unchanged
- `view_snapshot_matches_feed` — A,B,C load → `v_client_holding` exact CUSIP/qty rows for that `as_of_date`
- `view_no_cross_feed_security_blowup` — many clients on shared CUSIPs then target A,B,C → still exactly 3 view rows (PIT join regression)
- `view_as_of_date_isolation` — day1 AB / day2 A; each date’s view matches that day
- `view_multi_account_grouping` — ACC-0 (A,B) + ACC-1 (C); view grouped by account with cash
- `view_after_sell_and_readd` — AB→A→B→AB across dates; view tracks each day
- `view_empty_holdings_day` — full sell-off of securities → cash-only view rows that day; prior day unchanged
- `account_status_lifecycle` — ACTIVE→PENDING→UPDATING→INACTIVE→SUSPENDED keep A,B; CLOSED clears holdings
- `account_status_aliases` — feed aliases (Under Review, Restricted, …) persist as canonical enum; Closed clears
- `total_value_rejected` — mismatched total_value → `ops.feed_dlq`; no current portfolio rows
- `closed_with_holdings_dlq` — `CLOSED` + holdings → `ops.feed_dlq` (`CLOSED_WITH_HOLDINGS`); no portfolio write
- `unknown_account_status_dlq` — unrecognized status → `ops.feed_dlq` (`UNKNOWN_STATUS`); no portfolio write
- `account_balances_update` — new cash/total/as_of on same account; prior version closed
- `security_cusip_identity` — same CUSIP + new ticker → new `security_id`; old holding closes
- `holding_cross_account_isolation` — sell CUSIP from ACC-0 only; ACC-1 unchanged
- `partial_account_feed_dlq` — day1 ACC-0+ACC-1; day2 ACC-0 only → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`); seeded rows unchanged
- `duplicate_holding_cusip_in_account` — two same-CUSIP holdings in one account → last-wins quantity
- `at_most_one_current_row` — after AB→A→AB reload, one current row per client/account/holding key

UI: landing page has **Start integration tests**, a live log stream (SSE `/evals/run`), and a pass/failed/skipped dashboard. **Load test** posts one N-client zip; **Stress tests** generate N zips (M clients each) and post webhooks 100 ms apart (SSE `/stress/run`). E2E uses `PORTFOLIO_DATABASE_URL` (compose default: `postgresql://farther:farther@postgres:5432/farther`).

## Databases

- **`farther`** — portfolio user data. DDL: `postgres/init/01_schema.sql`. See [postgres/README.md](postgres/README.md).
- **`farther_ops`** — ops / ingest tracking (not user data). Created by `postgres/init/00_create_ops_db.sql`; schema `ops` from `02_ops_schema.sh`. Tables: `ops.webhook_event`, `ops.feed_file`, `ops.feed_dlq` (ETL poison / exhausted-unknown dead letters).
- **Stager:** polls `webhook_event` where `status = ACCEPTED`, claims **one** row (`FOR UPDATE SKIP LOCKED` → `PROCESSING` + `owner`), JVM `synchronized` so only one poll tick runs at a time per process, unzips to `/farther-feed/staging/{zip-file-name}/` (replaces prior extract dir), inserts `ops.feed_file` coordinates (unique on `zip_file_name` + `file_name`, `ON CONFLICT DO NOTHING`) + `PROCESSED` in one TX. Unzip/validation failures increment `attempt_count`; after 3 → terminal `FAILED` (ops console; vendor must send a new file). All DB units of work use Resilience4j retry (backoff + jitter); completion exhaustion releases back to `ACCEPTED` without burning unzip attempts so the next claim can re-unzip/replace. A **stale-claim sweeper** (every 5 min, scheduling pool size 2) returns `PROCESSING` rows with `claimed_at` older than 5 min to `ACCEPTED` (no `attempt_count` bump) so crash/hung claims cannot stick forever.
- **DB retry (ingest-api / stager / etl):** same defaults — max 3 attempts, 200ms initial interval, multiplier 2.0, jitter 0.5; retries `DataAccessException` / `TransactionException`; ignores integrity violations and empty-result. Env: `{INGEST|STAGER|ETL}_DB_RETRY_*`.
- **Kafka JDBC Source:** connector `feed-file-connector` polls new `ops.feed_file` rows (`incrementing` on `id`) → topic `portfolio` with key `client_id`. Topic has **4 partitions** (`kafka-init`). Config in `kafka/connectors/feed-file.json`.
- **ETL (`etl/`):** Kafka consumer group `farther-etl` on topic `portfolio`. Message is file coordinates (`absolute_path`, `client_id`, …), not the JSON body. Reads staging file, validates account `total_value` ≈ `sum(holdings.market_value)` (±0.02) — cash is a holding (`ticker=CASH`, `cusip=CASHUSD001`, `asset_class=CASH`) — then in **one transaction** upserts advisor → client → securities → accounts → holdings.

  **Versioning policy (demo):**
  - **Advisor** — insert if missing; never version (only `advisor_id`).
  - **Client** — insert if missing; new version if `first_name` / `last_name` / `email` / `advisor_id` change.
  - **Account** — **always** new version each feed (drives `as_of_date` + PIT for `v_client_holding`). Immutable fields `client_id`, `account_type`, `custodian`, `opened_date` must match current or → `ops.feed_dlq` (`ACCOUNT_IMMUTABLE`). `status` and `as_of_date` may change.
  - **Security** — identity is **`(cusip, ticker)`** among current rows. Lookup that pair: if found, reuse `security_id` and never version; if not, allocate a new `security_id`. Ticker (or CUSIP) change ⇒ new security; old holding closes, new holding opens. Description/`asset_class` do not version via the portfolio feed. Corporate actions / CUSIP-ticker corrections are out of scope for this demo (ops/backend only).
  - **Holding** — **always** close+insert a new version when present in the feed (even if qty/price unchanged), so portfolio value history is comparable across feeds. Absent from feed → close only (full snapshot). Duplicate `(cusip, ticker)` lines → last-wins after `total_value` validation.

  Account rows do **not** store `cash_balance` or `total_value`; `v_client_holding` computes them. **Client feeds are a full snapshot of open accounts:** omitting any current non-`CLOSED` account → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`). Closed accounts may be omitted. **Poison** failures insert `ops.feed_dlq` then ack. Transient DB/version conflicts retry. Portfolio DS = **`farther`**; DLQ DS = **`farther_ops`**. Staging mount is read-only.
- **Ops Console:** `ops-console/` — reads `farther_ops` + Connect REST + Kafka admin. Publish lag = min(JDBC offset lag, feed_file − topic messages) so Connect’s async offset commits don’t leave a false backlog after bursts. Consumer lag probes configured groups only (`KAFKA_CONSUMER_GROUPS`, default `farther-etl`). UI auto-refresh 2s. JDBC source `poll.interval.ms` 1000, `batch.max.rows` 2000. **DLQ page** (`#/dlq`): list/repair/select REPAIRED rows → **Resubmit** writes a zip under `FEED_LANDING_DIR`, POSTs ingest webhook (user JWT), marks `RESUBMITTED`. Background monitor: portfolio load → `PROCESSED`; new poison for same `event_id`/`client_id` (or webhook `FAILED`) → `ERRORED` with `related_dlq_id` shown as `ERRORED (id)`.
- Host dirs: landing `/Users/sanjuthomas/work/farther-feed/landing`, staging `/Users/sanjuthomas/work/farther-feed/staging` (`FEED_LANDING_HOST_PATH`, `FEED_STAGING_HOST_PATH`).
- Portfolio versioning: append-only `"in"` / `"out"`; current `"out" = 9999-12-31 23:59:59+00`; never DELETE; only `"out"` is updated on close.
- Account `status` is `portfolio.account_status` enum: `ACTIVE`, `PENDING`, `UPDATING`, `INACTIVE`, `SUSPENDED`, `CLOSED`. ETL normalizes feed aliases (`Under Review`→`PENDING`, `Restricted`→`INACTIVE`, etc.). Soft holds keep the holding snapshot; `CLOSED` requires an empty book (non-empty → `ops.feed_dlq`).
- Portfolio referential integrity: deferred constraint triggers (no declarative FKs). Parent must have a **current** row at COMMIT.
- CQRS read view: `portfolio.v_client_holding` (denormalized holdings for a client feed day). UI: `portfolio-ui/` at http://localhost:8095 (Keycloak client `portfolio-ui`).
- `ingest-api` and `stager` datasources point at **`farther_ops`**; `etl` points at **`farther`** (plus ops DS for DLQ).

## Repo layout

```
farther-be/
  AGENTS.md
  DESIGN_DECISIONS.md       # why/how: dual-write ban, DLQ, versioning, fan-out, CQRS, …
  README.md                 # overview + dataflow; links to service READMEs
  docker-compose.yml
  build-tools/              # shared Checkstyle config for Java modules
  .editorconfig
  .prettierrc.json
  postgres/README.md
  kafka/README.md
  keycloak/README.md
  harness/README.md
  ops-console/README.md
  portfolio-ui/README.md
  ingest-api/README.md
  stager/README.md
  etl/README.md
  .github/workflows/
```

## Quality gates

- Unit test coverage **≥ 80%** for every application we own:
  - `harness` (pytest-cov)
  - `ingest-api` (JaCoCo)
  - `stager` (JaCoCo)
  - `etl` (JaCoCo)
  - `ops-console` (Vitest / v8) — includes server and client/UI code, not only helpers
  - `portfolio-ui` (Vitest / v8) — includes server and client/UI code
- New apps should ship with the same **≥ 80%** gate before merge.
- **Lint / format** (enforced in CI alongside tests):
  - Java (`etl`, `ingest-api`, `stager`): Spotless (google-java-format AOSP + unused-import removal) + Checkstyle (`build-tools/checkstyle.xml`). Bound to `mvn verify`. Local format: `mvn -q spotless:apply`.
  - Harness: Ruff lint + format (`harness/ruff.toml`). Local: `ruff check --fix app tests && ruff format app tests`.
  - Ops console / portfolio-ui: ESLint + Prettier. Local: `npm run lint && npm run format`.
- **GitHub Actions** (`.github/workflows/`): path-filtered workflows per module enforce coverage + lint/format on PRs/`main` pushes. Manual full suite: Actions → **ci** → Run workflow.
  - Java: `mvn -B verify` (Spotless check + Checkstyle + JaCoCo)
  - Harness: `ruff check` / `ruff format --check` then `pytest` (`--cov-fail-under=80`)
  - Ops console / portfolio-ui: `npm run lint` / `npm run format:check` then `npm test` (Vitest thresholds lines/functions/statements 80, branches 70)
- **Mutation testing (Pitest)** for `ingest-api`, `stager`, and `etl`: mutation score **≥ 80%**.
  - Configured via `pitest-maven` + `pitest-junit5-plugin` in each module’s `pom.xml`.
  - **Before commit or push** of changes under those modules, run Pitest for every touched Java app and ensure the mutation gate passes (do not commit/push on a failing score):

```bash
cd ingest-api && mvn -q org.pitest:pitest-maven:mutationCoverage
cd stager && mvn -q org.pitest:pitest-maven:mutationCoverage
cd etl && mvn -q org.pitest:pitest-maven:mutationCoverage
```

  - HTML reports: each module’s `target/pit-reports/`.
  - Still optional in GitHub Actions CI; the pre-commit/push agent check is mandatory for Java module changes.

## Product policy (accounts vs holdings)

- **Holdings:** per-account feed list is a full snapshot — absent positions are closed.
- **Accounts:** client feeds are a full snapshot of open (non-`CLOSED`) accounts. Omitting any live non-closed account → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`). Closed accounts may be omitted.

## Out of scope (later)

Materialized read views, ETL change-detection skip, DLQ ops-console / repair.
