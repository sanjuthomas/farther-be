# Fan-out design — Kafka + CDC (on-prem style)

**Status:** conceptual target architecture (not what `docker-compose` runs today).  
**Companion:** [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) (current Postgres outbox poll), [fan-out-aws-native.md](fan-out-aws-native.md) (cloud alternative).

Today’s demo scales ETL by **polling** `ops.feed_file` with `SKIP LOCKED`. This page describes an on-prem-friendly evolution: keep the **transactional outbox**, but **stop polling** — stream insert events via **CDC into Kafka**, and let **ETL consumers** scale by partition subscription.

---

## Why change the hand-off?

| Today (poll) | Kafka + CDC |
|--------------|-------------|
| ETL replicas compete on the same table | Consumers pull from a log; scale by partitions / consumer group |
| Poll interval adds idle latency | Push-ish delivery after commit |
| DB is both store and work queue | DB remains source of truth; Kafka is the fan-out bus |
| Simple for a demo / small N | Fits on-prem clusters that already run Kafka / Debezium |

**Invariant we keep:** ingest only records the webhook; **stager** unzips and writes outbox rows. Kafka is **downstream of outbox commit**, not a dual write from the API.

---

## Conceptual flow (scaled down)

```mermaid
flowchart LR
  P[Producer] --> I[Ingest API]
  I --> W[(Webhook event)]
  W --> S[Stager]
  S --> O[(Outbox)]
  O --> C[CDC]
  C --> K[Kafka]
  K --> E[ETL ×N]
  E --> DB[(Portfolio DB)]
```

```
Producer → Ingest API → Webhook event → Stager → Outbox → CDC → Kafka → ETL → Portfolio DB
```

**Read left to right:**

1. **Producer** — drops a feed zip and notifies ingest (path + checksum), same as today.
2. **Ingest API** — authenticity, path jail, checksum; persists **`ops.webhook_event` only** (`ACCEPTED`). It does **not** unzip or write outbox rows.
3. **Stager** — claims the webhook, re-verifies checksum, unzips to staging storage, inserts unprocessed **`ops.feed_file`** (outbox) rows, marks the webhook `PROCESSED`.
4. **Outbox** — one row per staged client JSON; coordinates for ETL (path / client id), not the Kafka publish itself.
5. **CDC** — captures **INSERT** (and optionally status changes) from the outbox table (e.g. Debezium on Postgres WAL).
6. **Kafka** — topic keyed for ordered processing per client / file (see below).
7. **ETL** — consumer group; each instance processes messages, loads `portfolio.*`, emits completion / DLQ signals.
8. **Portfolio DB** — versioned write model; UI still reads as-of views.

What changes vs today is only the **ETL hand-off**: instead of ETL polling the outbox with `SKIP LOCKED`, **CDC → Kafka → consumers**. Ingest and stager stay the same shape.

---

## How the pieces fit

### Ingest vs stager (unchanged split)

| Service | Writes | Does not |
|---------|--------|----------|
| **Ingest API** | `ops.webhook_event` | Unzip, outbox, portfolio, Kafka |
| **Stager** | Staging files + `ops.feed_file` + webhook `PROCESSED` | Portfolio, Kafka |

### Outbox remains the system of record for “work to do”

- Stager **does not** publish to Kafka directly (avoids “DB committed, Kafka missed” dual-write bugs).
- CDC reads the WAL **after** the outbox insert commits → at-least-once events into Kafka.
- ETL must stay **idempotent** (payload SHA-256, SCD2 keys, mark processed) because CDC + Kafka are at-least-once.

### CDC

- Typical on-prem stack: **Debezium** (Postgres connector) → Kafka Connect → topic(s).
- Filter to outbox table inserts where `processed_at IS NULL` (or a dedicated “published” flag).
- Optional: also stream `processed_at` updates for lag dashboards / audit.

### Kafka

- **Topic** e.g. `feed.outbox.v1` — one message per outbox row (coordinates + ids, not giant JSON payloads).
- **Key** e.g. `client_id` (or `client_id + as_of_date`) so a single partition serializes conflicting loads for one client.
- **Payload on disk / object store** — message carries path / object key; ETL reads bytes like today.

### ETL consumers

- Consumer group `portfolio-etl`; add instances to raise throughput.
- On success: mark outbox processed (DB) **and/or** publish a completion topic; prefer still updating `ops.feed_file.processed_at` so ops lag stays truthful.
- On poison: DLQ topic + `ops.feed_dlq` (same product rules as today).
- Offset commit **after** successful load (or store consumer offsets carefully) so retries redeliver safely under idempotency.

---

## Scaling model

```
                         ┌─ ETL-1 ─┐
Stager → Outbox ─CDC─► Kafka ┼─ ETL-2 ─┼─► Portfolio DB
                         └─ ETL-N ─┘
```

- Raise **partitions** and **consumer instances** together.
- DB connections and portfolio write contention become the next bottleneck — not “who won the SKIP LOCKED race.”
- **Ingest** and **stager** remain independently scalable (stager still claims webhooks with `SKIP LOCKED`).

---

## Trade-offs vs current poll design

| Pros | Cons |
|------|------|
| Cleaner horizontal scale for ETL | Kafka + Connect + CDC ops burden |
| Decouples poll interval from lag | More moving parts for local demo |
| Natural backpressure / replay from offsets | Ordering only as strong as partitioning keys |
| Fits existing on-prem Kafka estates | Idempotency discipline is mandatory |

**When to prefer this:** on-prem or hybrid shops that already run Kafka, need many ETL workers, and want the outbox pattern without DB-as-queue hot spots.

**When to keep polling:** small replica counts, demo/SLO under ~30s with current compose, minimal ops surface.

---

## Mapping to today’s repo

| Today | Kafka + CDC variant |
|-------|---------------------|
| `ingest-api` → `ops.webhook_event` | Unchanged |
| `stager` unzip + `ops.feed_file` | Unchanged (still the outbox writer) |
| `etl` `FeedFileOutboxPoller` + `SKIP LOCKED` | Kafka consumer on CDC topic |
| `ops.feed_file` unprocessed rows | Same table; CDC source |
| Compose `etl` ×4 | Consumer group size ×N |
| Harness / ops lag on `processed_at` | Unchanged if ETL still marks outbox |

This document is design-only; the running stack remains the Postgres poll path until deliberately migrated.
