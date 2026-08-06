# farther-be — Agent / Contributor Guide

## Purpose

Client portfolio feed ingest path for a wealth-management platform.

- A zip of per-client JSON files lands on disk.
- A webhook notifies `ingest-api` (checksum verification, then ops persistence).
- Postgres: single DB `farther` with schemas `portfolio` (user book) and `ops` (webhook / outbox / DLQ).
- `ops.feed_file` is the ETL outbox; `etl` claims unprocessed rows, loads versioned rows into `portfolio.*`, then sets `processed_at` in the same DB transaction. Identical client JSON is skipped via `ops.feed_payload_applied` (SHA-256) — mark processed, no DLQ.

Architecture and design rationale: **[architecture/DESIGN_DECISIONS.md](architecture/DESIGN_DECISIONS.md)**. Conceptual fan-out variants and demo screenplay: **[architecture/](architecture/)**.

## Services

| Service | Stack | Port | Role |
|---|---|---|---|
| `postgres` | PostgreSQL 16 | `5433` (host) → `5432` (container) | DB `farther` (`portfolio.*` + `ops.*`) |
| `keycloak` | Keycloak | `8083` | IdP (realm `farther`) |
| `harness` | Python FastAPI + HTML | `8081` | Test UI: generate/upload zip, call webhook |
| `ops-console` | TypeScript (Hono + React) | `8085` | Ops UI: arrival, staging, outbox lag, DLQ repair/resubmit/requeue |
| `portfolio-ui` | TypeScript (Hono + React) | `8095` | Portfolio read UI: client + as-of date → `v_client_holding` |
| `ingest-api` | Spring Boot 4.1.0 | `8080` | JWT webhook receiver; landing path jail + checksum; writes `ops.webhook_event` |
| `stager` | Spring Boot 4.1.0 | `8090–8091` (×2, 1 CPU / 1GiB each) | Claims webhooks, re-verifies checksum, unzips, inserts unprocessed `ops.feed_file` |
| `etl` | Spring Boot 4.1.0 + Lombok | `8086–8089` (×4) | Polls outbox (`SKIP LOCKED` batch 50, lease 60s), parses staging JSON, versioned write to `portfolio.*` (load + `processed_at` one TX) |
| Observability Mesh | Collector / Prometheus / Grafana / SLO catalog | `4317–4318`, `8889`, `9092`, `3000`, `9090`, `9097`, `5434` | Metrics scrape + OpenSLO E2E SLO (see [observability/README.md](observability/README.md)) |

Bring everything up with (scaled workers; clean DB via tmpfs + `down -v`):

```bash
mkdir -p .farther-feed/landing .farther-feed/staging
docker compose down -v
docker compose up --build --scale stager=2 --scale etl=4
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

ingest-api reads the file at `absolute_path` **only if it resolves under `INGEST_LANDING_DIR`** (default `/farther-feed/landing`), rejects zips larger than `INGEST_MAX_ZIP_BYTES` (default 10 MiB → `413`), recomputes the checksum with the provided algorithm, and compares it to the harness checksum. On mismatch it returns `422` with `{ "event_id", "status": "rejected", "message" }` and does **not** write to the ops DB. Path outside landing → `400 rejected`. Missing/unreadable file → `400`. Unknown `checksum_algorithm` fails bean validation with `400`. Duplicate `absolute_path` → `400 rejected`. Duplicate `event_id` with the same `absolute_path` → `202 accepted` (at-least-once idempotent); same `event_id` with a different path → `400 rejected`. Landing mount is **read-only** on ingest-api.

On checksum match: persist the full webhook payload to `ops.webhook_event` (DB status `ACCEPTED`), then return `202`. If persistence fails, the caller does not get accepted. Later lifecycle values: `PROCESSING`, `PROCESSED` (`ops.webhook_event_status` enum).

Zip naming: `/farther-feed/landing/client-portfolio-{yyyyMMdd'T'HHmmss'Z'}.zip` (UTC).  
Host dir (default): `./.farther-feed/landing` (relative to the compose file) → mounted in harness + ingest-api as `/farther-feed/landing` (`FEED_LANDING_HOST_PATH` overrides the host side).  
JSON entries inside zip: `{client_id}.json`.

## Golden evals (harness)

The harness hosts live integration evals. Each case has one or more **labels** (e.g. `ingest`, `view`, `immutable`, `dlq`) shown as chips in the UI; click a label to filter the list (OR across selected labels). `section` still partitions **Integration** vs **DLQ** run suites.

- `checksum_match` — valid zip + matching SHA-256 → expect `202 accepted`
- `checksum_mismatch` — valid zip + wrong SHA-256 → expect `422 rejected`
- `file_missing` — webhook for a non-existent `absolute_path` (no file written) → expect `400 rejected`
- `unsupported_checksum_algorithm` — webhook with `checksum_algorithm=MD5` → expect `400 rejected` listing accepted values
- `blank_event_id` — webhook with empty `event_id` → expect `400 rejected`
- `duplicate_absolute_path` — accept once, then re-POST same `absolute_path` → expect `400 rejected` (already registered)
- `duplicate_event_id_idempotent` — accept once, then re-POST same `event_id` + `absolute_path` → expect `202 accepted`
- `poison_pill_zip` — zip-slip archive accepted by ingest → stager unzip fails 3× → webhook `FAILED` + `ops.feed_dlq` (`STAGING_FAILED`; no `feed_file`; ops may retry staging → `ACCEPTED`)
- `staging_checksum_failed_dlq` — valid zip accepted, landing bytes tampered → stager checksum fails 3× → webhook `FAILED` + `ops.feed_dlq` (`STAGING_FAILED`)
- `stager_e2e` — zip → webhook → poll `ops.*` until webhook `PROCESSED` + `feed_file` rows
- `pipeline_e2e` — zip → webhook → stager → poll `farther.portfolio.*` until current advisor/client/account/holding/security rows appear; live log includes end-to-end duration
- `multi_client_pipeline` — zip with N=3 unique clients → webhook → stager → portfolio for the whole run
- `entity_version_bump` — load same advisor/client/account/security/holding IDs twice via distinct zips → account+holding current versions become 2; unchanged advisor/client/security stay at version 1
- `duplicate_payload_checksum_skip` — identical client JSON bytes twice via distinct zips → matching payload SHA-256; second outbox marked processed with `terminal_outcome=duplicate_payload` (+ checksum); no `ops.feed_dlq`; portfolio versions stay at 1
- `holding_snapshot` — one account: seed A,B → qty change A,B (new same-day versions) → add C → omit B/C to leave A only → sell all → re-add A,B; assert CUSIP set + holding versions each step for that `as_of_date`
- `holding_alternating` — day1 A,B → day2 A only → day3 B only (swap/re-open) → day4 A,B; assert closes + re-opens across days
- `client_profile_change` — same `client_id` reloaded with new last name + email; current client row matches and `version_number` ≥ 2
- `client_advisor_change` — same `client_id`, new `advisor_id`; current client points at new advisor; both advisors keep a current row
- `malformed_json_no_partial_write` — truncated JSON → `ops.feed_dlq` (`MALFORMED_JSON`); seeded portfolio rows unchanged
- `view_snapshot_matches_feed` — A,B,C load → `v_client_holding` exact CUSIP/qty rows for that `as_of_date`
- `view_no_cross_feed_security_blowup` — many clients on shared CUSIPs then target A,B,C → still exactly 3 view rows (PIT join regression)
- `view_as_of_date_isolation` — day1 AB / day2 A; each date’s view matches that day
- `view_three_day_holding_changes` — same client+accounts across 3 as_of days with distinct holdings/qty; view matches each day and prior days stay stable
- `view_multi_account_grouping` — ACC-0 (A,B) + ACC-1 (C); view grouped by account with cash
- `view_after_sell_and_readd` — AB→A→B→AB across dates; view tracks each day
- `view_empty_holdings_day` — full sell-off of securities → cash-only view rows that day; prior day unchanged
- `account_status_lifecycle` — ACTIVE→PENDING→UPDATING→INACTIVE→SUSPENDED keep A,B; CLOSED clears holdings
- `account_status_aliases` — feed aliases (Under Review, Restricted, …) persist as canonical enum; Closed clears
- `total_value_rejected` — mismatched total_value → `ops.feed_dlq`; no current portfolio rows
- `future_last_updated_dlq` — `last_updated` after current UTC → `FUTURE_LAST_UPDATED`; only historic snapshots accepted
- `closed_with_holdings_dlq` — `CLOSED` + holdings → `ops.feed_dlq` (`CLOSED_WITH_HOLDINGS`); no portfolio write
- `unknown_account_status_dlq` — unrecognized status → `ops.feed_dlq` (`UNKNOWN_STATUS`); no portfolio write
- `account_opened_date_immutable_dlq` / `account_type_immutable_dlq` / `account_custodian_immutable_dlq` / `account_client_id_immutable_dlq` — immutable field change → `ACCOUNT_IMMUTABLE`; seeded rows unchanged
- `missing_field_dlq` — missing `total_value` → `MISSING_FIELD`
- `type_mismatch_dlq` — non-numeric quantity → `TYPE_MISMATCH`
- `type_mismatch_dlq_repair_resubmit` — `TYPE_MISMATCH` → ops-console repair (correct types) → resubmit → portfolio load + DLQ `PROCESSED`
- `client_id_mismatch_dlq` — zip entry vs JSON `client_id` → `CLIENT_ID_MISMATCH`
- `account_balances_update` — new cash/total/`as_of_date` on same account; current day matches; prior-day row remains in history
- `security_cusip_identity` — same CUSIP + new ticker → new `security_id`; old holding closes
- `holding_cross_account_isolation` — sell CUSIP from ACC-0 only; ACC-1 unchanged
- `partial_account_feed_dlq` — day1 ACC-0+ACC-1; day2 ACC-0 only → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`); seeded rows unchanged
- `duplicate_holding_cusip_in_account` — two same-CUSIP holdings in one account → last-wins quantity
- `at_most_one_current_row` — after AB→A→AB reload, one current row per client/account/holding key

UI: landing page has **Start integration tests**, a live log stream (SSE `/evals/run`), and a pass/failed/skipped dashboard. **Load test** posts one N-client zip; **Stress tests** generate N zips (M clients each) and post webhooks 100 ms apart (SSE `/stress/run`). E2E uses `PORTFOLIO_DATABASE_URL` (compose default: `postgresql://farther:farther@postgres:5432/farther`).

## Databases

- **`farther`** — single Postgres database. DDL: [`postgres/init/01_schema.sql`](postgres/init/01_schema.sql) (drops/recreates schemas `portfolio` + `ops`). See [postgres/README.md](postgres/README.md).
  - **`portfolio.*`** — versioned user book (`advisor`, `client`, `account`, `security`, `holding`, `v_client_holding`).
  - **`ops.*`** — `webhook_event`, `feed_file` (ETL outbox), `feed_payload_applied` (payload SHA-256), `feed_dlq`.
- **Stager:** polls `webhook_event` where `status = ACCEPTED`, claims **one** row (`FOR UPDATE SKIP LOCKED` → `PROCESSING` + `owner`), jails `absolute_path` under landing root, re-verifies stored SHA-256, unzips to `/farther-feed/staging/{zip-file-name}/`, inserts `ops.feed_file` (`processed_at` NULL) + `PROCESSED` in one TX. Unzip/validation failures increment `attempt_count`; after 3 → `ops.feed_dlq` (`STAGING_FAILED`) + webhook `FAILED` in one TX. Claim lease **60s**; stale-claim sweeper every **15s**. Scheduling pool size **2** (poller + sweeper).
- **DB retry (ingest-api / stager / etl):** same defaults — max 3 attempts, 200ms initial interval, multiplier 2.0, jitter 0.5; retries `DataAccessException` / `TransactionException`; ignores integrity violations and empty-result. Env: `{INGEST|STAGER|ETL}_DB_RETRY_*`.
- **Observability Mesh:** Compose includes `observability/` (OTel Collector → Prometheus → Grafana + packed OpenSLO catalog). Seeded SLO `farther-pipeline-e2e-30s-30d` (99% of client files queryable within 30s of webhook accept, 30-day rolling). Micrometer: `farther.ingest.webhook`, `farther.stager.claim` / `farther.stager.process`, `farther.etl.feed_file`, E2E `farther.pipeline.e2e`. Details: [observability/README.md](observability/README.md).
- **ETL outbox path:** unprocessed `ops.feed_file` rows are the hand-off. ETL soft-claims a batch (`FOR UPDATE SKIP LOCKED`, default **50**, lease **60s** ≈ 2× E2E SLO), loads each staging file in isolation (unexpected failure releases that claim and continues the batch), then sets `processed_at` + `terminal_outcome` (`loaded` / `duplicate_payload` / poison / …) on success, duplicate payload, or durable DLQ. Transient failures bump `attempt_count` then release; after `ETL_TRANSIENT_RETRY_MAX_ATTEMPTS` (default 3) → `TRANSIENT_EXHAUSTED` DLQ (ops can **Requeue outbox**).
- **ETL (`etl/`):** outbox poller claims `ops.feed_file` coordinates (`absolute_path`, `client_id`, …), not the JSON body. Reads staging bytes, records SHA-256 in `ops.feed_payload_applied` (duplicate → mark processed, no portfolio write), validates account `total_value` ≈ `sum(holdings.market_value)` (±0.02) — cash is a holding (`ticker=CASH`, `cusip=CASHUSD001`, `asset_class=CASH`) — then in **one transaction** upserts advisor → client → securities → accounts → holdings.

  **Versioning policy (demo):**
  - **Advisor** — insert if missing (`ON CONFLICT DO NOTHING` on live `(advisor_id, out)`); never version (only `advisor_id`). SCD2 `"in"`/`"out"`.
  - **Client** — insert if missing; new version if `first_name` / `last_name` / `email` / `advisor_id` change. SCD2 `"in"`/`"out"`.
  - **Account** — day-scoped append-only (no `"out"`). Unique `(account_id, as_of_date, version_number DESC)`. Same-day corrections bump `version_number`; view takes latest for that day. Immutable fields `client_id`, `account_type`, `custodian`, `opened_date` must match latest prior version or → `ops.feed_dlq` (`ACCOUNT_IMMUTABLE`).
  - **Security** — identity is **`(cusip, ticker)`** among current rows. Lookup that pair: if found, reuse `security_id` and never version; if not, allocate a new `security_id` and insert with `ON CONFLICT DO NOTHING` on the live `(cusip, ticker)` index, then re-read the live row so concurrent ETL workers converge. SCD2 `"in"`/`"out"`. Description/`asset_class` do not version via the portfolio feed.
  - **Holding** — day-scoped append-only (no `"out"`), with `as_of_date` and `account_version_number` (ties to `account.version_number` for that day). Unique `(account_id, security_id, as_of_date, version_number DESC)`. Present in feed → insert next version for that day; absent → no row for that day (closed for the day). Duplicate `(cusip, ticker)` lines → last-wins after `total_value` validation.

  Account rows do **not** store `cash_balance` or `total_value`; `v_client_holding` computes them. **Client feeds are a full snapshot of open accounts as of the feed day:** omitting any non-`CLOSED` account whose latest version has `as_of_date <=` feed day → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`). Closed accounts may be omitted. **`last_updated` must be ≤ current UTC** (historic snapshots only) or → `ops.feed_dlq` (`FUTURE_LAST_UPDATED`). **Poison** failures insert `ops.feed_dlq` then set `processed_at`. **Duplicate payload** (same client JSON SHA-256 already in `ops.feed_payload_applied`) marks `processed_at` without DLQ. Unique day-version conflicts and other transient DB errors burn `attempt_count` then release (or `TRANSIENT_EXHAUSTED` DLQ when exhausted; ops may requeue). Soft-claim lease is heartbeated per row before load. Single DS = **`farther`** (portfolio + ops). Load and `processed_at` share one TX. Staging mount is read-only.
- **Ops Console:** `ops-console/` — reads `ops.*` (+ `portfolio.*` counts) on `farther`. Outbox lag = unprocessed `ops.feed_file` rows (`processed_at IS NULL`). UI auto-refresh 2s. **DLQ page** (`#/dlq`): list/repair/select REPAIRED rows → **Resubmit** writes a zip under `FEED_LANDING_DIR`, POSTs ingest webhook (user JWT), marks `RESUBMITTED`. **Requeue outbox** (`POST /api/dlq/:dlqId/requeue`) for `TRANSIENT_EXHAUSTED` (NEW/ERRORED): clears `feed_file.processed_at` / `attempt_count` so ETL retries. **Retry staging** (`POST /api/dlq/:dlqId/retry-staging`) for `STAGING_FAILED` (NEW/ERRORED): resets webhook to `ACCEPTED` (clears `attempt_count` / `failed_at`). Background monitor: portfolio load → `PROCESSED`; new poison for same `event_id`/`client_id` (or webhook `FAILED`) → `ERRORED` with `related_dlq_id` shown as `ERRORED (id)`.
- Host dirs: landing `./.farther-feed/landing`, staging `./.farther-feed/staging` (relative to compose file; override with `FEED_LANDING_HOST_PATH`, `FEED_STAGING_HOST_PATH`).
- Portfolio versioning: advisor/client/security use SCD2 `"in"`/`"out"` (`CURRENT_OUT`); account/holding use `as_of_date` + `version_number` (no `"out"`). Never DELETE.
- Account `status` is `portfolio.account_status` enum: `ACTIVE`, `PENDING`, `UPDATING`, `INACTIVE`, `SUSPENDED`, `CLOSED`. ETL normalizes feed aliases (`Under Review`→`PENDING`, `Restricted`→`INACTIVE`, etc.). Soft holds keep the holding snapshot; `CLOSED` requires an empty book (non-empty → `ops.feed_dlq`).
- Portfolio referential integrity: deferred constraint triggers (no declarative FKs). Holding requires an account row for the same `(account_id, as_of_date, account_version_number)`; client/security parents use live SCD2 rows at COMMIT. **Client requires a current advisor** (`advisor_id` NOT NULL + trigger); missing/blank feed `advisor_id` → `MISSING_FIELD` DLQ. Advisors may have zero current clients after reassignment.
- CQRS read view: `portfolio.v_client_holding` — latest account/holding version per `as_of_date`, joined on `(account_id, as_of_date, account_version_number)` (client/security PIT at `account.in`). UI: `portfolio-ui/` at http://localhost:8095 (Keycloak client `portfolio-ui`).
- `ingest-api`, `stager`, and `etl` all use **`farther`** (`ops.*` / `portfolio.*`).

## Repo layout

```
farther-be/
  AGENTS.md
  architecture/             # DESIGN_DECISIONS, data-flow, DEMO_SCREENPLAY, Kafka/AWS fan-out, multi-custodian, adversarial review
  README.md                 # overview + dataflow; links to service READMEs
  docker-compose.yml
  build-tools/              # shared Checkstyle config for Java modules
  .editorconfig
  .prettierrc.json
  postgres/README.md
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

### Before commit or push (mandatory for agents)

**Always run the same CI gate locally for every module you changed, and only commit/push when it is green.** Do not rely on GitHub Actions to catch format, lint, coverage, or unit-test failures. A push that fails Prettier/Spotless/Ruff is a process failure — fix and re-run locally first.

1. Identify touched modules (`ops-console`, `portfolio-ui`, `harness`, `etl`, `ingest-api`, `stager`, …).
2. Apply auto-format where needed (`npm run format`, `mvn -q spotless:apply`, `ruff format`), then run the **check** commands CI uses (`format:check`, `spotless:check` via `mvn verify`, `ruff format --check`).
3. Run the full module gate below — not a single test class/file — so coverage thresholds match Actions.
4. For Java app changes, also run Pitest (see below) and wait for a passing mutation score.
5. Only then `git commit` / `git push`.

```bash
# portfolio-ui / ops-console
cd portfolio-ui && npm run lint && npm run format:check && npm test
cd ops-console && npm run lint && npm run format:check && npm test

# harness
cd harness && ruff check app tests && ruff format --check app tests && pytest

# Java (ingest-api / stager / etl)
cd ingest-api && mvn -B verify
cd stager && mvn -B verify
cd etl && mvn -B verify
```

### Coverage, lint, CI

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
  - Ops console / portfolio-ui: ESLint + Prettier. Local: `npm run lint && npm run format` (then `npm run format:check` before commit).
- **GitHub Actions** (`.github/workflows/`): path-filtered workflows per module enforce coverage + lint/format on PRs/`main` pushes. Manual full suite: Actions → **ci** → Run workflow.
  - Java: `mvn -B verify` (Spotless check + Checkstyle + JaCoCo)
  - Harness: `ruff check` / `ruff format --check` then `pytest` (`--cov-fail-under=80`)
  - Ops console / portfolio-ui: `npm run lint` / `npm run format:check` then `npm test` (Vitest thresholds lines/functions/statements 80, branches **70**)
  - **Golden evals** (`.github/workflows/golden-evals.yml`): boots compose pipeline from scratch (postgres, Keycloak, ingest, **1× stager**, **1× etl**, ops-console, harness), password-grants an admin JWT, runs **integration then DLQ** suites via `python -m app.evals.cli --section all --fail-on-skip`. Also included in manual **ci**. Local:
    ```bash
    mkdir -p /tmp/farther-feed/{landing,staging}
    export FEED_LANDING_HOST_PATH=/tmp/farther-feed/landing FEED_STAGING_HOST_PATH=/tmp/farther-feed/staging
    docker compose -f docker-compose.yml -f docker-compose.ci.yml up --build -d \
      --scale stager=1 --scale etl=1 \
      postgres keycloak ingest-api stager etl ops-console harness
    docker compose -f docker-compose.yml -f docker-compose.ci.yml exec harness \
      python -m app.evals.cli --section all --fail-on-skip
    ```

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
- **Accounts:** client feeds are a full snapshot of open (non-`CLOSED`) accounts as of the feed day (`as_of_date <=` feed day). Omitting any such account → `ops.feed_dlq` (`PARTIAL_ACCOUNT_FEED`). Closed accounts may be omitted.

## Out of scope (later)

- Materialized / refreshed read models beyond `portfolio.v_client_holding`
- Client SCD2 event-time guard and per-`client_id` ETL advisory lock (accepted under ordered daily opening-balance feed; see [assumptions.md](assumptions.md))
- Observability Mesh / correlated traces (deferred; see [assumptions.md](assumptions.md))
