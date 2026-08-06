# Design decisions

How the farther-be portfolio feed pipeline is shaped: the choices we made, why, and how they show up in the code.

Companion docs: [AGENTS.md](../AGENTS.md) (agent/contributor guide), [assumptions.md](../assumptions.md) (product assumptions), service READMEs under each module.

---

## Pipeline at a glance

```
landing zip → ingest-api (checksum + landing path jail) → ops.webhook_event
  → stager ×N (re-verify checksum / unzip) → staging files + ops.feed_file (unprocessed)
  → etl ×N (SKIP LOCKED claim batch → load → processed_at or durable DLQ)
  → farther.portfolio.* (one client file = one TX)
  → portfolio.v_client_holding → portfolio-ui
```

Ops and portfolio share one database **`farther`** (schemas **`ops`** + **`portfolio`**). Still no dual write of the same fact into two stores; schema boundaries keep ownership clear. Load + `processed_at` can share one local TX.

---

## 1. No dual writes

**Decision.** Each durable fact has a single writer for its domain.

| Fact | Writer | Store |
|------|--------|--------|
| “A zip arrived and passed integrity” | `ingest-api` | `ops.webhook_event` only |
| “Zip contents are staged; per-client file coordinates exist” | `stager` | `ops.feed_file` (+ filesystem staging) |
| “Portfolio entities for this client file” | `etl` | `portfolio.*` |
| “This feed file was poison” / “outbox row is done” | `etl` | `ops.feed_dlq` / `ops.feed_file.processed_at` (same DB TX as load/DLQ) |

**How.**

- `FeedWebhookService` verifies checksum then inserts `ops.webhook_event`; it never writes portfolio tables. Rejected webhooks write **nothing**.
- Stager, ingest-api, and ETL all use `farther` (`docker-compose.yml`).
- ETL soft-claims outbox rows in a short TX, then loads portfolio + sets `processed_at` (or DLQ + mark) in one follow-up TX.

**Why.** Dual writes force distributed consistency problems (which write won? how do you reconcile?). Single-writer ownership keeps each step’s contract simple and auditable.

---

## 2. No distributed transactions

**Decision.** Reliability comes from **durable hand-offs + idempotent retries**, not 2PC/XA across Postgres and disk.

**How.**

1. **Ingest:** persist `ACCEPTED` **before** returning `202`. Caller retries on network failure; unique `absolute_path` / `event_id` make re-POST safe.
2. **Stager:** claim → unzip to disk → one DB TX (`feed_file` inserts + `PROCESSED`). If DB completion fails after unzip, release back to `ACCEPTED` so another claim can redo (staging dir is replaceable).
3. **ETL outbox:** soft-claim unprocessed `feed_file` rows (`SKIP LOCKED` batch) in a short TX; then **one TX** for portfolio load (or durable DLQ) + `processed_at`. Release claim on transient failure. Disk staging stays outside the DB TX.

**Why.** XA across filesystem + DB is still fragile. Same-database schemas let load completion and outbox mark commit atomically without 2PC.

---

## 3. Deduplication at every layer

**Decision.** Every hop must tolerate at-least-once delivery without corrupting state.

| Layer | Mechanism |
|-------|-----------|
| Webhook | `UNIQUE (absolute_path)` → `400`; `UNIQUE (event_id)` → `202` when path matches (at-least-once), else `400` |
| Staging coordinates | `UNIQUE (zip_file_name, file_name)` + `ON CONFLICT DO NOTHING` |
| Outbox | Soft claim + `processed_at` NULL until done; reclaims stale claims |
| **Payload bytes** | `ops.feed_payload_applied` PK on SHA-256 of staged client JSON; insert in the load TX before portfolio writes. Duplicate → mark `feed_file` processed (idempotent success), **not** DLQ |
| Portfolio rows | SCD2 live via `(business key, "out")`; account/holding via `(…, as_of_date, version_number DESC)` |
| Same-feed holdings | Collapse duplicate `(cusip, ticker)` to **last-wins** after `total_value` validation |

**Why.** At-least-once is the realistic delivery model for webhooks and schedulers. Dedup/idempotency is cheaper and safer than chasing exactly-once everywhere. Content-addressed payload skip stops a re-staged identical JSON from bumping account/holding versions again.

---

## 4. Every step is observable and retryable

**Decision.** Ops tables and service behavior must answer “where is this feed?” and “can we safely try again?”

**Observable.**

- `ops.webhook_event.status`: `ACCEPTED` → `PROCESSING` → `PROCESSED` | `FAILED` (plus `attempt_count`, `owner`, `claimed_at`, `processed_at`).
- `ops.feed_file`: one row per staged client JSON; `processed_at` NULL until ETL loads successfully or durable-DLQs. Transient failures bump `attempt_count`; after `ETL_TRANSIENT_RETRY_MAX_ATTEMPTS` → `TRANSIENT_EXHAUSTED` DLQ + mark processed. Ops can **Requeue outbox** from that DLQ to clear `processed_at` / reset attempts.
- `ops.feed_dlq`: poison / exhausted-unknown with error code, detail, path; lifecycle `NEW` → `REPAIRED` → `RESUBMITTED` → `PROCESSED` | `ERRORED` (related new `dlq_id` when resubmit fails again).
- **Ops console:** arrival, staging, outbox lag (unprocessed `feed_file`), and a **DLQ page** (`#/dlq`) for live poison cases (inspect / repair / select / resubmit via landing zip + webhook; monitor advances status).
- Harness eval SSE logs for integration/DLQ runs.
- **Java SLIs:** Micrometer timers — `farther.ingest.webhook` (outcome/reason), `farther.stager.stage` (outcome), `farther.etl.feed_file` (outcome/error_code), `farther.etl.outbox_wait`, E2E latency `farther.pipeline.e2e` (**success-only**: webhook `recorded_at` → ETL processed on load / duplicate skip; poison excluded so it cannot pollute p99), and availability `farther.pipeline.terminal` (all durable outcomes). Logs include MDC `event_id` (and `client_id` / `feed_file_id` / `webhook_event_id` where known). Cardinality stays on outcomes, never raw IDs.
- **Observability Mesh tenant** ([observabilitymesh.com](http://observabilitymesh.com/)): `observability/` compose — OTel Collector scrapes actuator, Prometheus + Sloth rules from OpenSLO catalog (latency `farther-pipeline-e2e-30s-30d` + availability `farther-pipeline-terminal-success-30d`), Grafana dashboard. See [observability/README.md](../observability/README.md).

**Retryable.**

- Shared **Resilience4j** DB retry (3 attempts, backoff + jitter) on ingest / stager / etl.
- Stager unzip failures burn attempts; after 3 → `ops.feed_dlq` (`STAGING_FAILED`) + webhook `FAILED` (ops may reset to `ACCEPTED`, or vendor sends a new file). Completion DB failures **do not** burn attempts—release to `ACCEPTED`.
- ETL: poison → DLQ + mark `processed_at`; duplicate payload checksum → mark `processed_at` (no DLQ); unique/version conflicts and other transient DB errors → increment `attempt_count` then release claim (or `TRANSIENT_EXHAUSTED` DLQ when budget exhausted); unknown → limited in-poller retries then DLQ + mark processed. Soft-claim lease is heartbeated before each load; unexpected per-row failures release the claim so the rest of the batch continues.
- Stale `PROCESSING` webhook claims reclaimed by sweeper (see §11).

**Why.** A morning custodian drop must not die in a black box. Operators need status, lag, and a clear retry story without manual offset surgery.

---

## 5. Selective entity versioning

**Decision.** Not everything is versioned the same way. Versioning cost follows **what history we need for demos and PIT reads**.

| Entity | Policy | Rationale |
|--------|--------|-----------|
| **Advisor** | Insert if missing (`ON CONFLICT DO NOTHING` on live out); **never** version | Feed carries only `advisor_id`; no advisor attributes to historize. Concurrent ETL first-seen inserts converge without unique-violation transients |
| **Client** | New version if name / email / `advisor_id` change | Profile history matters; churn without change should not inflate versions. **No event-time guard** on `last_updated` vs live `event_timestamp` — accepted under one ordered opening-balance feed per client per day ([assumptions.md](../assumptions.md)); late older-day replay with a profile/`advisor_id` change is out of scope |
| **Account** | Append day-scoped version (`as_of_date` + `version_number`); **no `"out"`** | Same-day corrections bump version; view = latest for that day |
| **Security** | Identity `(cusip, ticker)`; insert if missing (`ON CONFLICT DO NOTHING` then re-read); **never** version via feed | Instrument master is not this feed’s job; concurrent first-seen inserts converge on one `security_id` |
| **Holding** | Append day-scoped version when present; absent ⇒ no row for that day | Full snapshot without close-current; `as_of_date` on holding |

**Temporal model.** Advisor/client/security: SCD2 `"in"`/`"out"` with live `"out" = 9999-12-31…`. Account/holding: `"in"` + `version_number` per `as_of_date` (unique DESC index); never `DELETE`. Immutable account fields (`client_id`, `account_type`, `custodian`, `opened_date`) → `ACCOUNT_IMMUTABLE` DLQ rather than silent overwrite.

**Why.** Blanket versioning of advisors/securities would create noise without product value. Day-scoped account/holding versions handle out-of-order days and same-day corrections without SCD2 close races.

---

## 6. Testability: unit, integration, load, stress

**Decision.** Quality gates match the risk of a money-adjacent pipeline.

| Level | What | Where |
|-------|------|--------|
| **Unit** | Service/repo logic; JaCoCo **≥ 80%**; Pitest mutation **≥ 80%** (Java) | `etl/`, `ingest-api/`, `stager/` + GHA workflows |
| **Integration / golden** | Real zip → webhook → stager → outbox → ETL → DB assertions | Harness evals (`/evals/run`, sections `integration` / `dlq`) |
| **Load** | One zip with N clients; duration logged | Harness `/load/run` |
| **Stress** | N zips × M clients, webhooks ~100 ms apart | Harness `/stress/run` |
| **Hygiene** | Spotless + Checkstyle; Ruff; ESLint + Prettier | `build-tools/`, CI lint steps |

**Why.** Unit tests catch policy bugs early; harness evals pin end-to-end contracts (including DLQ “no partial write”); load/stress expose fan-out and lag behavior under burst.

---

## 7. DLQ: no silent loss of unprocessed data

**Decision.** Failures that cannot be applied must be **recorded and marked done**, never skipped.

**How.**

- Poison feeds (`PoisonFeedException` / `FeedErrorCode`: `MALFORMED_JSON`, `TOTAL_VALUE`, `FUTURE_LAST_UPDATED`, `PARTIAL_ACCOUNT_FEED`, `ACCOUNT_IMMUTABLE`, `CLOSED_WITH_HOLDINGS`, …) → insert `ops.feed_dlq` → **then** set `processed_at`.
- Transient/unknown failures do not mark the outbox row processed until DLQ or success (unknown retries then DLQ).
- Terminal stager `FAILED` keeps the webhook row for ops visibility and pairs with `STAGING_FAILED` DLQ so ops can reset to `ACCEPTED`; vendor may also re-send a new file (new `absolute_path`).
- Table-only DLQ in `ops.feed_dlq`—simple to query from ops tooling.

**Why.** Losing a morning positions file is worse than parking it with an error code. Mark-after-DLQ prevents infinite poison loops while preserving evidence.

---

## 8. Maintainability and independent deployability

**Decision.** Each application is its own deployable unit with its own CI.

**How.**

- Separate modules: `ingest-api`, `stager`, `etl`, `ops-console`, `portfolio-ui`, `harness`, plus shared `postgres/` / `keycloak/`.
- Compose builds distinct images; path-filtered GitHub Actions per module; umbrella `ci` workflow for full suite.
- Clear ownership of **schemas** (`ops` vs `portfolio`) in one DB `farther`, and auth clients (Keycloak).

**Why.** A stager fix should not require rebuilding ETL. Independent pipelines keep blast radius and release cadence aligned with ownership.

---

## 9. Fan-out for staging and ETL

**Decision.** Parallelism is horizontal at the stages that do I/O-heavy or per-file work.

| Stage | Fan-out | Coordination |
|-------|---------|--------------|
| **Stager** | Compose **×2** (1 CPU / 1 GiB each) | `FOR UPDATE SKIP LOCKED` claims one `ACCEPTED` webhook per worker |
| **ETL** | Compose **×4** | Soft-claim unprocessed `feed_file` rows (`SKIP LOCKED`, batch default **50**, lease **60s**) |

**Why.** Staging is zip/disk bound; ETL is per-client-file bound. Replicas + SKIP LOCKED scale throughput without one giant process. **No per-`client_id` advisory lock** — accepted under one JSON file ↔ one client and no concurrent in-flight outbox rows for the same `client_id` ([assumptions.md](../assumptions.md)).

---

## 10. Closed for reckless change; open for extension and scale-out

**Decision.** Prefer **scale-out** (more replicas / larger outbox batches) over scale-up, and keep extension points explicit.

**How.**

- Resource **limits** per replica (not “give the box more RAM and hope”).
- Async pipeline, idempotent upserts, failure isolation—designed for a growing client base (`assumptions.md`).
- Documented out-of-scope extensions: materialized read refresh beyond `v_client_holding` (`AGENTS.md`). Payload SHA-256 skip (`ops.feed_payload_applied`) and DLQ ops-console repair/resubmit/requeue are **in**.
- Outbox batch size / lease and replica counts are configuration, not code forks.
- Conceptual next-step fan-out designs (not running in compose): [Kafka + CDC on-prem](fan-out-kafka-on-prem.md), [AWS native S3/Lambda](fan-out-aws-native.md), [multi-custodian isolation](multi-custodian-scale-out.md).

**“Closed for change”** here means: core contracts stay stable—checksum-before-accept, one-file-one-TX, DLQ-before-mark-processed, selective versioning—while you can add replicas, evals, and UI surfaces without rewriting the spine.

---

## 11. Runaway / stuck scheduler protection

**Decision.** A hung stager poll must not strand work forever or monopolize the JVM scheduler.

**How.**

1. **Per-process lock:** `synchronized` around claim + unzip + complete so one JVM never overlaps two poll ticks (`StagingScheduler`).
2. **Scheduling pool size 2:** poll and **stale-claim sweeper** can run on separate threads (`application.yml`).
3. **Stale-claim sweeper (every ~15 s):** `PROCESSING` rows with `claimed_at` older than lease (**60s**, ~2× E2E SLO) → back to `ACCEPTED` **without** bumping `attempt_count`, under a Postgres advisory lock so replicas don’t fight. ETL outbox soft-claim lease is the same **60s**; batch default **50** so a claimed set finishes inside the lease (only the current row is heartbeated).
4. **Bounded unzip attempts:** bad zips go `FAILED` + `STAGING_FAILED` DLQ after 3 tries instead of infinite reclaim loops.

**Why.** Schedulers that “just keep going” are a classic production failure mode (thread pile-up, stuck leases). Explicit lease reclaim + mutual exclusion keeps the queue moving after crashes. Lease/sweep tuned to the 30s SLO so SIGKILL recovery is ~60–75s, not minutes.

---

## 12. Schema design: normalize the custodian feed

**Companion:** [postgres/README.md](../postgres/README.md) — table catalog, versioning mechanics, deferred RI, and ER diagram.

**Decision.** Accept a nested custodian JSON snapshot; persist a **normalized** write model.

**How.**

- Feed: snake_case JSON, nested advisor/client/accounts/holdings/securities (`FeedParser`).
- Portfolio: `advisor`, `client`, `account`, `security`, `holding` tables with bi-temporal windows.
- Feed-only fields (`total_value`, aliases) validated then discarded or mapped—accounts do **not** store `cash_balance` / `total_value` columns.
- Account status aliases → canonical `portfolio.account_status` enum.
- Referential integrity via **deferred constraint triggers** (parent must have a live row at COMMIT)—compatible with ordered inserts inside one TX.
- Ops keeps the raw webhook payload as JSONB for audit; portfolio does not.

**Client requires an advisor (asymmetric).** Every client feed must carry a non-blank `advisor_id`. ETL rejects missing/blank at parse (`MISSING_FIELD` → `ops.feed_dlq`, no portfolio write). The write model mirrors that: `portfolio.client.advisor_id` is `NOT NULL`, and deferred trigger `client_requires_current_advisor` requires a **current** `portfolio.advisor` row at COMMIT (ETL upserts the advisor first in the same TX). The reverse is allowed: an advisor may exist with zero current clients (e.g. after `client_advisor_change` reassignment—advisors are insert-if-missing and never closed). Party ↔ advisor is 1:1 in this feed ([assumptions.md](../assumptions.md)).

**Why.** Dashboards and integrity rules need relational structure. Keeping cash/total as derived (or as holdings) avoids duplicating amounts that the feed already expresses as lines. A client without an assigned advisor is not a valid book entry for this product; orphan advisors after reassignment are expected.

---

## 13. CQRS: write model vs read via view

**Decision.** Separate the versioned write path from the query shape the UI needs.

**How.**

- **Commands / writes:** ETL upserts versioned tables only.
- **Queries:** `portfolio.v_client_holding`—latest account/holding version for a `client_id` + feed `as_of_date`, joined on holding `account_version_number` = account `version_number` (client/security point-in-time at account `"in"`).
- **portfolio-ui** reads the view; it does not reconstruct joins ad hoc for the happy path.

**Why.** PIT joins over versioned tables are easy to get wrong (cross-feed security blowups). A single view encodes the read contract; harness `view_*` evals lock it down.

---

## 14. All-or-nothing atomic writes per feed file

**Decision.** One client JSON file ⇒ **one Postgres transaction**. Partial application is a bug.

**How.**

- `@Transactional` on portfolio load: advisor → client → securities → accounts → holdings; any failure rolls back.
- **Open-account coverage:** every live non-`CLOSED` account for the client must appear in the feed, else `PARTIAL_ACCOUNT_FEED` (TX never commits). Closed accounts may be omitted.
- Holdings within an account are a full snapshot for that `as_of_date` (absent ⇒ no row for the day).
- Stager completion (coordinates + `PROCESSED`) is likewise one TX.
- Poison paths write DLQ only—seeded portfolio rows remain untouched (pinned by harness DLQ evals).

**Why.** A half-applied morning book is worse than a delayed or DLQ’d one. Aligns with “custodian feed is source of truth for that as-of.”

---

## 15. Additional choices worth keeping

### Cash is a holding, not account columns
Cash is modeled as `ticker=CASH`, `cusip=CASHUSD001`, `asset_class=CASH`. It participates in `total_value` checks and the holding snapshot/versioning rules, and appears in `v_client_holding`. Avoids a second balance channel that can drift from the book.

### Integrity before accept (and again before stage)
Checksum and landing-path jail are verified **before** any `ops.webhook_event` insert. Stager re-jails the path and re-verifies the stored SHA-256 before unzip (closes TOCTOU on a RW landing mount). Garbage never enters the pipeline as `ACCEPTED`; tampered zips fail staging attempts. **Zip-slip** is blocked at unpack. **Decompression ratio / aggregate expand caps** in `ZipUnpacker` are **not** implemented — accepted risk for this solution; mitigated by configurable ingest zip byte cap (`INGEST_MAX_ZIP_BYTES`, default 10 MiB). Likewise, ETL loads staging JSON with `Files.readAllBytes` (no separate staging size guard) — accepted for this demo under the same ingest cap + 1 GiB replica memory envelope.

### Coordinates in the outbox, payload on disk
`ops.feed_file` rows carry **file coordinates** (`absolute_path`, `client_id`, …), not the full portfolio JSON. ETL claims those rows and reads staging (mount **read-only** for etl). Large payloads stay on disk.

### Auth split by concern
UIs: Authorization Code + PKCE. `ingest-api`: JWT resource server + realm role `admin`. Same IdP (Keycloak), different client shapes—least privilege for automation vs browsers. **Audience / `azp` checks are not enforced** (issuer + role only) — accepted for this single-realm demo.

### CREATE-only DDL (no migration trail)
`postgres/init` scripts drop and recreate `portfolio` + `ops`. Demo workflow is volume wipe → init scripts. Schema evolution = edit the CREATE scripts; do not introduce ALTER migrations for this exercise.

### Unknown feed JSON fields are dropped
`FeedParser` uses the default ObjectMapper (no fail-on-unknown-properties). Extra keys from the custodian are ignored so additive feed changes do not break loads. Missing/invalid **required** fields still fail the parse/load and go to DLQ. This is intentional forward-compatibility, not a gap.

### Account lifecycle vs book
Soft statuses keep holdings; `CLOSED` requires an empty book (`CLOSED_WITH_HOLDINGS` → DLQ). Prevents “closed but still holding” data lies.

### Two schemas by domain
`portfolio` (user book) vs `ops` (pipeline control plane) in database `farther`. Same fate for backups; clear ownership and a single local TX for ETL completion.

### SLO-oriented demo bias
Assumptions target ~1k clients under ~30s end-to-end for the demo SLO, with room to grow via fan-out rather than heroic single-node tuning.

---

## Decision summary

| # | Principle | One-line implementation |
|---|-----------|-------------------------|
| 1 | No dual writes | Single writer per store/domain |
| 2 | No distributed TX | Durable stages + local TX (load + processed_at atomic); disk still outside 2PC |
| 3 | Dedup everywhere | Uniques, ON CONFLICT, outbox claims, payload SHA-256, live-row indexes, last-wins |
| 4 | Observable + retryable | Status enums, console outbox lag + **DLQ page**, Resilience4j, claim release / DLQ |
| 5 | Selective versioning | Advisor/security stable; client on change; account/holding always |
| 6 | Test pyramid + harness | Unit/Pitest, golden evals, load, stress |
| 7 | No silent loss | DLQ then mark processed; terminal FAILED visible |
| 8 | Independent deploys | Module per service + path CI |
| 9 | Fan-out | Stager ×2 SKIP LOCKED; ETL ×4 outbox batch claims |
| 10 | Scale-out + extension | Replicas/batch/config; stable core contracts |
| 11 | Scheduler safety | synchronized poll, pool=2, stale reclaim, attempt cap |
| 12 | Normalize feed | Relational write model; map/discard feed-only fields; client requires current advisor |
| 13 | CQRS | Versioned writes; `v_client_holding` reads |
| 14 | Atomic per file | One TX; full open-account + holding snapshot |

When in doubt: **prefer a recorded failure over an ambiguous success**, and **prefer another replica over a bigger box**.
