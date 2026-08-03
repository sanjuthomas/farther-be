# Design decisions

How the farther-be portfolio feed pipeline is shaped: the choices we made, why, and how they show up in the code.

Companion docs: [AGENTS.md](AGENTS.md) (agent/contributor guide), [assumptions.md](assumptions.md) (product assumptions), service READMEs under each module.

---

## Pipeline at a glance

```
landing zip → ingest-api (checksum + landing path jail) → ops.webhook_event
  → stager ×N (re-verify checksum / unzip) → staging files + ops.feed_file (unpublished)
  → stager outbox (SKIP LOCKED → Kafka) → topic portfolio (coordinates only)
  → etl ×N → farther.portfolio.* (one client file = one TX)
  → portfolio.v_client_holding → portfolio-ui
```

Ops state lives in **`farther_ops`**. Portfolio user data lives in **`farther`**. They are separate databases on purpose—no XA, no dual write of the same fact into both.

---

## 1. No dual writes

**Decision.** Each durable fact has a single writer for its domain.

| Fact | Writer | Store |
|------|--------|--------|
| “A zip arrived and passed integrity” | `ingest-api` | `ops.webhook_event` only |
| “Zip contents are staged; per-client file coordinates exist” | `stager` | `ops.feed_file` (+ filesystem staging) |
| “Portfolio entities for this client file” | `etl` | `farther.portfolio.*` |
| “This feed file was poison” | `etl` | `ops.feed_dlq` (ops DS only) |

**How.**

- `FeedWebhookService` verifies checksum then inserts `ops.webhook_event`; it never writes portfolio tables. Rejected webhooks write **nothing**.
- Stager’s datasource is `farther_ops` only (`docker-compose.yml`).
- ETL loads portfolio on the `farther` datasource; DLQ uses a separate ops datasource (`DataSourceConfig`).

**Why.** Dual writes force distributed consistency problems (which write won? how do you reconcile?). Single-writer ownership keeps each step’s contract simple and auditable.

---

## 2. No distributed transactions

**Decision.** Reliability comes from **durable hand-offs + idempotent retries**, not 2PC/XA across Postgres, Kafka, and disk.

**How.**

1. **Ingest:** persist `ACCEPTED` **before** returning `202`. Caller retries on network failure; unique `absolute_path` / `event_id` make re-POST safe.
2. **Stager:** claim → unzip to disk → one DB TX (`feed_file` inserts + `PROCESSED`). If DB completion fails after unzip, release back to `ACCEPTED` so another claim can redo (staging dir is replaceable).
3. **Publish:** stager claimed outbox (`published_at IS NULL` + `FOR UPDATE SKIP LOCKED`) produces to Kafka; Kafka is the buffer, not a participant in portfolio TX.
4. **ETL:** load file in one local Postgres TX; on poison, insert `ops.feed_dlq` **then** ack the Kafka offset. Transient failures retry; offset does not advance until success or DLQ.

**Why.** XA across file system + Kafka + two databases is operationally fragile. Explicit stage state machines are easier to reason about, observe, and recover.

---

## 3. Deduplication at every layer

**Decision.** Every hop must tolerate at-least-once delivery without corrupting state.

| Layer | Mechanism |
|-------|-----------|
| Webhook | `UNIQUE (absolute_path)`, `UNIQUE (event_id)` → duplicate path rejected |
| Staging coordinates | `UNIQUE (zip_file_name, file_name)` + `ON CONFLICT DO NOTHING` |
| Kafka | Message key = `client_id` (same client → same partition → ordered per client) |
| Portfolio rows | Partial unique indexes on `(business key, "out")` → at most one **live** row |
| Same-feed holdings | Collapse duplicate `(cusip, ticker)` to **last-wins** after `total_value` validation |

**Why.** At-least-once is the realistic delivery model for webhooks, schedulers, Connect, and Kafka consumers. Dedup/idempotency is cheaper and safer than chasing exactly-once everywhere.

---

## 4. Every step is observable and retryable

**Decision.** Ops tables and service behavior must answer “where is this feed?” and “can we safely try again?”

**Observable.**

- `ops.webhook_event.status`: `ACCEPTED` → `PROCESSING` → `PROCESSED` | `FAILED` (plus `attempt_count`, `owner`, `claimed_at`, `processed_at`).
- `ops.feed_file`: one row per staged client JSON; `published_at` NULL until stager produces to Kafka (claimed outbox).
- `ops.feed_dlq`: poison / exhausted-unknown with error code, detail, path, Kafka offsets; lifecycle `NEW` → `REPAIRED` → `RESUBMITTED` → `PROCESSED` | `ERRORED` (related new `dlq_id` when resubmit fails again).
- **Ops console:** arrival, staging, Kafka publish/consumer lag, and a **DLQ page** (`#/dlq`) for live poison cases (inspect / repair / select / resubmit via landing zip + webhook; monitor advances status).
- Harness eval SSE logs for integration/DLQ runs.

**Retryable.**

- Shared **Resilience4j** DB retry (3 attempts, backoff + jitter) on ingest / stager / etl.
- Stager unzip failures burn attempts; after 3 → terminal `FAILED` (vendor must send a new file). Completion DB failures **do not** burn attempts—release to `ACCEPTED`.
- Kafka: poison → DLQ + ack; transient → retry; unknown → limited retries then DLQ (`KafkaErrorHandlerConfig`).
- Stale `PROCESSING` claims reclaimed by sweeper (see §11).

**Why.** A morning custodian drop must not die in a black box. Operators need status, lag, and a clear retry story without manual offset surgery.

---

## 5. Selective entity versioning

**Decision.** Not everything is versioned the same way. Versioning cost follows **what history we need for demos and PIT reads**.

| Entity | Policy | Rationale |
|--------|--------|-----------|
| **Advisor** | Insert if missing; **never** version | Feed carries only `advisor_id`; no advisor attributes to historize |
| **Client** | New version if name / email / `advisor_id` change | Profile history matters; churn without change should not inflate versions |
| **Account** | **Always** new version each feed | Drives `as_of_date` and point-in-time joins for `v_client_holding`; balances/status/as-of move daily |
| **Security** | Identity `(cusip, ticker)`; reuse; **never** version via feed | Instrument master is not this feed’s job; ticker/CUSIP change ⇒ new `security_id`, old holding closes |
| **Holding** | **Always** close+insert when present; absent ⇒ close | Full snapshot; comparable market values across feed days even if qty unchanged |

**Temporal model.** Append-only `"in"` / `"out"`; live row has `"out" = 9999-12-31…`; never `DELETE`. Immutable account fields (`client_id`, `account_type`, `custodian`, `opened_date`) → `ACCOUNT_IMMUTABLE` DLQ rather than silent overwrite.

**Why.** Blanket versioning of advisors/securities would create noise without product value. Account/holding always-version supports the read view and “what did we believe that morning?” questions.

---

## 6. Testability: unit, integration, load, stress

**Decision.** Quality gates match the risk of a money-adjacent pipeline.

| Level | What | Where |
|-------|------|--------|
| **Unit** | Service/repo logic; JaCoCo **≥ 80%**; Pitest mutation **≥ 80%** (Java) | `etl/`, `ingest-api/`, `stager/` + GHA workflows |
| **Integration / golden** | Real zip → webhook → stager → Kafka → ETL → DB assertions | Harness evals (`/evals/run`, sections `integration` / `dlq`) |
| **Load** | One zip with N clients; duration logged | Harness `/load/run` |
| **Stress** | N zips × M clients, webhooks ~100 ms apart | Harness `/stress/run` |
| **Hygiene** | Spotless + Checkstyle; Ruff; ESLint + Prettier | `build-tools/`, CI lint steps |

**Why.** Unit tests catch policy bugs early; harness evals pin end-to-end contracts (including DLQ “no partial write”); load/stress expose fan-out and lag behavior under burst.

---

## 7. DLQ: no silent loss of unprocessed data

**Decision.** Failures that cannot be applied must be **recorded and acked**, never skipped.

**How.**

- Poison feeds (`PoisonFeedException` / `FeedErrorCode`: `MALFORMED_JSON`, `TOTAL_VALUE`, `PARTIAL_ACCOUNT_FEED`, `ACCOUNT_IMMUTABLE`, `CLOSED_WITH_HOLDINGS`, …) → insert `ops.feed_dlq` → **then** Kafka ack.
- Recoverer refuses to advance offsets past transient/unknown failures until DLQ or success.
- Terminal stager `FAILED` keeps the webhook row for ops visibility; vendor re-sends a new file (new `absolute_path`).
- Table-only DLQ in `farther_ops` (no separate Kafka DLT topic)—simple to query from ops tooling.

**Why.** Losing a morning positions file is worse than parking it with an error code. Ack-after-DLQ prevents infinite poison loops while preserving evidence.

---

## 8. Maintainability and independent deployability

**Decision.** Each application is its own deployable unit with its own CI.

**How.**

- Separate modules: `ingest-api`, `stager`, `etl`, `ops-console`, `portfolio-ui`, `harness`, plus shared `postgres/` / `kafka/` / `keycloak/`.
- Compose builds distinct images; path-filtered GitHub Actions per module; umbrella `ci` workflow for full suite.
- Clear ownership of datasources (ops vs portfolio) and auth clients (Keycloak).

**Why.** A stager fix should not require rebuilding ETL. Independent pipelines keep blast radius and release cadence aligned with ownership.

---

## 9. Fan-out for staging and ETL

**Decision.** Parallelism is horizontal at the stages that do I/O-heavy or per-file work.

| Stage | Fan-out | Coordination |
|-------|---------|--------------|
| **Stager** | Compose **×2** (1 CPU / 1 GiB each) | `FOR UPDATE SKIP LOCKED` claims one `ACCEPTED` webhook per worker |
| **ETL** | Compose **×4** | Consumer group `farther-etl`; topic **`portfolio` has 4 partitions**; key=`client_id` |

**Why.** Staging is zip/disk bound; ETL is per-client-file bound. Replicas + SKIP LOCKED / partitions scale throughput without one giant process. Partitioning by `client_id` preserves per-client ordering.

---

## 10. Closed for reckless change; open for extension and scale-out

**Decision.** Prefer **scale-out** (more replicas / partitions) over scale-up, and keep extension points explicit.

**How.**

- Resource **limits** per replica (not “give the box more RAM and hope”).
- Async pipeline, idempotent upserts, failure isolation—designed for a growing client base (`assumptions.md`).
- Documented out-of-scope extensions: DLQ ops-console/repair, materialized read refresh, feed change-detection skip (`AGENTS.md`).
- Connector knobs (`poll.interval.ms`, `batch.max.rows`) and replica counts are configuration, not code forks.

**“Closed for change”** here means: core contracts stay stable—checksum-before-accept, one-file-one-TX, DLQ-before-ack, selective versioning—while you can add replicas, partitions, evals, and UI surfaces without rewriting the spine.

---

## 11. Runaway / stuck scheduler protection

**Decision.** A hung stager poll must not strand work forever or monopolize the JVM scheduler.

**How.**

1. **Per-process lock:** `synchronized` around claim + unzip + complete so one JVM never overlaps two poll ticks (`StagingScheduler`).
2. **Scheduling pool size 2:** poll and **stale-claim sweeper** can run on separate threads (`application.yml`).
3. **Stale-claim sweeper (every ~5 min):** `PROCESSING` rows with `claimed_at` older than lease → back to `ACCEPTED` **without** bumping `attempt_count`, under a Postgres advisory lock so replicas don’t fight.
4. **Bounded unzip attempts:** bad zips go `FAILED` after 3 tries instead of infinite reclaim loops.

**Why.** Schedulers that “just keep going” are a classic production failure mode (thread pile-up, stuck leases). Explicit lease reclaim + mutual exclusion keeps the queue moving after crashes.

---

## 12. Schema design: normalize the custodian feed

**Decision.** Accept a nested custodian JSON snapshot; persist a **normalized** write model.

**How.**

- Feed: snake_case JSON, nested advisor/client/accounts/holdings/securities (`FeedParser`).
- Portfolio: `advisor`, `client`, `account`, `security`, `holding` tables with bi-temporal windows.
- Feed-only fields (`total_value`, aliases) validated then discarded or mapped—accounts do **not** store `cash_balance` / `total_value` columns.
- Account status aliases → canonical `portfolio.account_status` enum.
- Referential integrity via **deferred constraint triggers** (parent must have a live row at COMMIT)—compatible with ordered inserts inside one TX.
- Ops keeps the raw webhook payload as JSONB for audit; portfolio does not.

**Why.** Dashboards and integrity rules need relational structure. Keeping cash/total as derived (or as holdings) avoids duplicating amounts that the feed already expresses as lines.

---

## 13. CQRS: write model vs read via view

**Decision.** Separate the versioned write path from the query shape the UI needs.

**How.**

- **Commands / writes:** ETL upserts versioned tables only.
- **Queries:** `portfolio.v_client_holding`—denormalized holdings for a `client_id` + feed `as_of_date`, with computed cash and account totals (point-in-time at account `"in"`).
- **portfolio-ui** reads the view; it does not reconstruct joins ad hoc for the happy path.

**Why.** PIT joins over versioned tables are easy to get wrong (cross-feed security blowups). A single view encodes the read contract; harness `view_*` evals lock it down.

---

## 14. All-or-nothing atomic writes per feed file

**Decision.** One client JSON file ⇒ **one Postgres transaction**. Partial application is a bug.

**How.**

- `@Transactional` on portfolio load: advisor → client → securities → accounts → holdings; any failure rolls back.
- **Open-account coverage:** every live non-`CLOSED` account for the client must appear in the feed, else `PARTIAL_ACCOUNT_FEED` (TX never commits). Closed accounts may be omitted.
- Holdings within an account are a full snapshot (absent ⇒ close).
- Stager completion (coordinates + `PROCESSED`) is likewise one TX.
- Poison paths write DLQ only—seeded portfolio rows remain untouched (pinned by harness DLQ evals).

**Why.** A half-applied morning book is worse than a delayed or DLQ’d one. Aligns with “custodian feed is source of truth for that as-of.”

---

## 15. Additional choices worth keeping

### Cash is a holding, not account columns
Cash is modeled as `ticker=CASH`, `cusip=CASHUSD001`, `asset_class=CASH`. It participates in `total_value` checks and the holding snapshot/versioning rules, and appears in `v_client_holding`. Avoids a second balance channel that can drift from the book.

### Integrity before accept (and again before stage)
Checksum and landing-path jail are verified **before** any `ops.webhook_event` insert. Stager re-jails the path and re-verifies the stored SHA-256 before unzip (closes TOCTOU on a RW landing mount). Garbage never enters the pipeline as `ACCEPTED`; tampered zips fail staging attempts.

### Coordinates on the bus, payload on disk
Kafka messages carry **file coordinates** (`absolute_path`, `client_id`, …), not the full portfolio JSON. Stager’s claimed outbox publishes them; ETL reads staging (mount **read-only** for etl). Large payloads do not bloat the topic.

### Auth split by concern
UIs: Authorization Code + PKCE. `ingest-api`: JWT resource server + realm role `admin`. Same IdP (Keycloak), different client shapes—least privilege for automation vs browsers.

### Account lifecycle vs book
Soft statuses keep holdings; `CLOSED` requires an empty book (`CLOSED_WITH_HOLDINGS` → DLQ). Prevents “closed but still holding” data lies.

### Two databases by domain
`farther` (user portfolio) vs `farther_ops` (pipeline control plane). Ops tooling and DLQ never share fate with portfolio storage quotas/backups the same way.

### SLO-oriented demo bias
Assumptions target ~1k clients under ~30s end-to-end for the demo SLO, with room to grow via fan-out rather than heroic single-node tuning.

---

## Decision summary

| # | Principle | One-line implementation |
|---|-----------|-------------------------|
| 1 | No dual writes | Single writer per store/domain |
| 2 | No distributed TX | Durable stages + local TX + ack after success/DLQ |
| 3 | Dedup everywhere | Uniques, ON CONFLICT, keys, live-row indexes, last-wins |
| 4 | Observable + retryable | Status enums, console lag + **DLQ page**, Resilience4j, Kafka/DLQ retries |
| 5 | Selective versioning | Advisor/security stable; client on change; account/holding always |
| 6 | Test pyramid + harness | Unit/Pitest, golden evals, load, stress |
| 7 | No silent loss | DLQ then ack; terminal FAILED visible |
| 8 | Independent deploys | Module per service + path CI |
| 9 | Fan-out | Stager ×2 SKIP LOCKED; ETL ×4 / 4 partitions |
| 10 | Scale-out + extension | Replicas/partitions/config; stable core contracts |
| 11 | Scheduler safety | synchronized poll, pool=2, stale reclaim, attempt cap |
| 12 | Normalize feed | Relational write model; map/discard feed-only fields |
| 13 | CQRS | Versioned writes; `v_client_holding` reads |
| 14 | Atomic per file | One TX; full open-account + holding snapshot |

When in doubt: **prefer a recorded failure over an ambiguous success**, and **prefer another replica over a bigger box**.
