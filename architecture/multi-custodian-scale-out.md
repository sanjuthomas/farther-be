# Multi-custodian scale-out design

**Status:** conceptual target architecture (not what `docker-compose` runs today).  
**Companion:** [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) (core principles), [fan-out-kafka-on-prem.md](fan-out-kafka-on-prem.md), [fan-out-aws-native.md](fan-out-aws-native.md).

Today's demo runs a **single-custodian** pipeline: one landing zone, one staging zone, one outbox table, shared stagers and ETL workers. This page describes a **multi-custodian** scale-out model with **total storage and compute isolation** per custodian — enabling independent scaling, failure isolation, and tenant-safe operations.

---

## Why multi-custodian isolation?

| Single-custodian (today) | Multi-custodian (isolated) |
|--------------------------|---------------------------|
| Shared landing zone | Per-custodian landing zone |
| Shared staging zone | Per-custodian staging zone |
| Single `ops.feed_file` outbox | Per-custodian outbox table |
| Stagers process any zip | Stagers scoped to one custodian |
| ETL workers poll one outbox | ETL workers scoped to one custodian's outbox |
| Noisy neighbor: one custodian's volume spike affects others | Total isolation: custodians scale independently |
| Single point of failure for all custodians | Blast radius contained per custodian |

**Use case:** A wealth-management platform onboards multiple custodians (e.g., Schwab, Fidelity, Pershing). Each custodian sends feeds at different times, volumes, and formats. Custodian A's morning burst should not delay Custodian B's processing. A poison feed from Custodian C should not DLQ or slow feeds from others.

---

## Conceptual architecture

```mermaid
flowchart TB
  subgraph CustodianA["Custodian A (isolated)"]
    direction LR
    LA[Landing Zone A]
    SA[Staging Zone A]
    OA[(Outbox A)]
    STA[Stager A ×N]
    ETLA[ETL A ×M]
    
    LA --> STA
    STA --> SA
    STA --> OA
    OA --> ETLA
  end

  subgraph CustodianB["Custodian B (isolated)"]
    direction LR
    LB[Landing Zone B]
    SB[Staging Zone B]
    OB[(Outbox B)]
    STB[Stager B ×N]
    ETLB[ETL B ×M]
    
    LB --> STB
    STB --> SB
    STB --> OB
    OB --> ETLB
  end

  subgraph CustodianC["Custodian C (isolated)"]
    direction LR
    LC[Landing Zone C]
    SC[Staging Zone C]
    OC[(Outbox C)]
    STC[Stager C ×N]
    ETLC[ETL C ×M]
    
    LC --> STC
    STC --> SC
    STC --> OC
    OC --> ETLC
  end

  subgraph SharedServices["Shared services"]
    I[Ingest API]
    W[(ops.webhook_event)]
    P[(portfolio.*)]
    KC[Keycloak]
  end

  I --> W
  W -->|route by custodian| STA
  W -->|route by custodian| STB
  W -->|route by custodian| STC
  ETLA --> P
  ETLB --> P
  ETLC --> P
```

**Read top to bottom:**

1. **Ingest API** — shared entry point; authenticates, validates checksum, persists `ops.webhook_event` with a `custodian_id` discriminator.
2. **Webhook routing** — stagers claim webhooks filtered by their assigned custodian.
3. **Per-custodian landing zone** — isolated filesystem or object-store prefix for incoming zips.
4. **Per-custodian staging zone** — isolated filesystem or object-store prefix for unzipped JSON.
5. **Per-custodian outbox table** — e.g., `ops.feed_file_schwab`, `ops.feed_file_fidelity`, or a partitioned `ops.feed_file` with `custodian_id`.
6. **Per-custodian stager fleet** — claim webhooks for that custodian only; write to that custodian's outbox.
7. **Per-custodian ETL fleet** — poll that custodian's outbox only; load to shared portfolio schema.
8. **Shared portfolio** — all custodians write to the same `portfolio.*` tables (business keys include `custodian_id` where needed).

---

## Isolation boundaries

### 1. Storage isolation

| Component | Single-custodian | Multi-custodian |
|-----------|------------------|-----------------|
| **Landing** | `/farther-feed/landing/` | `/farther-feed/landing/{custodian}/` or S3 prefix `s3://feeds/{custodian}/landing/` |
| **Staging** | `/farther-feed/staging/` | `/farther-feed/staging/{custodian}/` or S3 prefix `s3://feeds/{custodian}/staging/` |
| **Outbox** | `ops.feed_file` | `ops.feed_file_{custodian}` (separate tables) **or** `ops.feed_file` partitioned by `custodian_id` |
| **DLQ** | `ops.feed_dlq` | Same table with `custodian_id` column for filtering |
| **Payload applied** | `ops.feed_payload_applied` | Add `custodian_id` to PK or separate tables |

**Why separate outbox tables?** Per-custodian outbox tables allow:
- Independent vacuuming / maintenance windows
- Per-custodian table-level locks (no cross-custodian contention)
- Easier to drop / archive a custodian's history
- Clearer ownership in ops dashboards

**Alternative: partitioned outbox.** Postgres partitioning by `custodian_id` achieves similar isolation with one logical table. Trade-off: simpler application code vs. slightly more complex DDL and partition maintenance.

---

### 2. Compute isolation

| Component | Single-custodian | Multi-custodian |
|-----------|------------------|-----------------|
| **Stager** | Shared pool claims any `ACCEPTED` webhook | Fleet per custodian: `stager-schwab`, `stager-fidelity`, etc. |
| **ETL** | Shared pool polls `ops.feed_file` | Fleet per custodian: `etl-schwab`, `etl-fidelity`, etc. |
| **Scaling** | All custodians share replica count | Scale each custodian's fleet independently |

**Configuration per fleet:**

```yaml
# stager-schwab (example)
STAGER_CUSTODIAN_ID: schwab
STAGER_LANDING_DIR: /farther-feed/landing/schwab
STAGER_STAGING_DIR: /farther-feed/staging/schwab
STAGER_OUTBOX_TABLE: ops.feed_file_schwab

# etl-schwab (example)
ETL_CUSTODIAN_ID: schwab
ETL_STAGING_DIR: /farther-feed/staging/schwab
ETL_OUTBOX_TABLE: ops.feed_file_schwab
```

**Stager claim filter:** Add `custodian_id = :custodianId` to the `SKIP LOCKED` query:

```sql
SELECT * FROM ops.webhook_event
WHERE status = 'ACCEPTED'
  AND custodian_id = :custodianId
FOR UPDATE SKIP LOCKED
LIMIT 1
```

**ETL outbox filter:** Same pattern:

```sql
SELECT * FROM ops.feed_file_schwab  -- or partitioned table with custodian filter
WHERE processed_at IS NULL
FOR UPDATE SKIP LOCKED
LIMIT 50
```

---

### 3. Webhook routing

The ingest API remains a single entry point. Custodian is determined by:

1. **Path convention:** `/webhooks/v1/feeds/{custodian}/client-portfolio` — custodian extracted from URL.
2. **Payload field:** `feed.custodian_id` in the webhook JSON.
3. **Auth claim:** JWT `custodian` claim for M2M clients.

Persisted in `ops.webhook_event.custodian_id` for downstream routing.

```mermaid
flowchart LR
  P[Producer] -->|POST /webhooks/v1/feeds/schwab/...| I[Ingest API]
  I -->|custodian_id=schwab| W[(webhook_event)]
  W -->|claim WHERE custodian_id=schwab| SS[Stager Schwab]
```

---

## Scaling model

```
Custodian A (high volume)         Custodian B (low volume)
─────────────────────────         ─────────────────────────
  Landing A                         Landing B
      │                                 │
  Stager A ×4                       Stager B ×1
      │                                 │
  Staging A                         Staging B
      │                                 │
  Outbox A                          Outbox B
      │                                 │
  ETL A ×8                          ETL B ×2
      │                                 │
      └──────────► portfolio.* ◄────────┘
```

**Scale independently:**

- Custodian A sends 10k clients/day at market open → scale `stager-a ×4`, `etl-a ×8`.
- Custodian B sends 500 clients/day at noon → `stager-b ×1`, `etl-b ×2` is sufficient.
- Custodian A's morning burst does not starve Custodian B's noon feeds.

**Resource limits per fleet:** Each custodian's stager/ETL can have dedicated CPU/memory limits:

```yaml
services:
  stager-schwab:
    deploy:
      replicas: 4
      resources:
        limits:
          cpus: '1'
          memory: 1G

  stager-fidelity:
    deploy:
      replicas: 1
      resources:
        limits:
          cpus: '0.5'
          memory: 512M
```

---

## Failure isolation

| Failure scenario | Single-custodian impact | Multi-custodian impact |
|------------------|------------------------|------------------------|
| Poison zip from Custodian A | DLQ entry; other custodians unaffected if fast DLQ | DLQ entry in A's pipeline; B and C continue normally |
| Custodian A stager crash | All custodians delayed until restart | Only Custodian A delayed; B and C continue |
| Custodian A feed volume spike | ETL queue backs up for everyone | Only Custodian A's outbox backs up |
| Custodian A outbox table bloat | Vacuum affects shared table | Vacuum isolated to A's outbox |
| Custodian A schema change | Requires coordinated migration | Can migrate A's tables independently |

---

## Ops console changes

The ops console adapts to multi-custodian by adding a **custodian filter**:

```
┌─────────────────────────────────────────────────────────────┐
│ Ops Console                          [Custodian: All ▼]    │
├─────────────────────────────────────────────────────────────┤
│  Arrivals   │  Staging   │  Outbox Lag   │  DLQ            │
│  ─────────────────────────────────────────────────────────  │
│  Schwab:     45 accepted   12 processing   3 unprocessed   │
│  Fidelity:   12 accepted    2 processing   0 unprocessed   │
│  Pershing:    8 accepted    1 processing   1 unprocessed   │
└─────────────────────────────────────────────────────────────┘
```

**DLQ page:** Filter by `custodian_id`; resubmit routes to the correct custodian's landing zone.

---

## Database schema changes

### Option A: Separate tables per custodian

```sql
-- Custodian-specific outbox tables
CREATE TABLE ops.feed_file_schwab   (LIKE ops.feed_file INCLUDING ALL);
CREATE TABLE ops.feed_file_fidelity (LIKE ops.feed_file INCLUDING ALL);
CREATE TABLE ops.feed_file_pershing (LIKE ops.feed_file INCLUDING ALL);

-- Add custodian_id to webhook_event for routing
ALTER TABLE ops.webhook_event ADD COLUMN custodian_id TEXT NOT NULL;
CREATE INDEX idx_webhook_event_custodian_status 
  ON ops.webhook_event (custodian_id, status) 
  WHERE status = 'ACCEPTED';

-- DLQ remains shared with custodian filter
ALTER TABLE ops.feed_dlq ADD COLUMN custodian_id TEXT NOT NULL;
CREATE INDEX idx_feed_dlq_custodian ON ops.feed_dlq (custodian_id);
```

### Option B: Partitioned outbox table

```sql
-- Partitioned by custodian_id
CREATE TABLE ops.feed_file (
  id              UUID PRIMARY KEY,
  custodian_id    TEXT NOT NULL,
  -- ... other columns ...
) PARTITION BY LIST (custodian_id);

CREATE TABLE ops.feed_file_schwab   PARTITION OF ops.feed_file FOR VALUES IN ('schwab');
CREATE TABLE ops.feed_file_fidelity PARTITION OF ops.feed_file FOR VALUES IN ('fidelity');
CREATE TABLE ops.feed_file_pershing PARTITION OF ops.feed_file FOR VALUES IN ('pershing');
```

### Portfolio schema

Portfolio tables remain shared. Add `custodian_id` to business keys where needed:

```sql
-- Account uniqueness includes custodian
ALTER TABLE portfolio.account ADD COLUMN custodian_id TEXT NOT NULL;
-- Unique constraint becomes (custodian_id, account_id, as_of_date, version_number)
```

Or keep `custodian` as a feed metadata field on `advisor` (custodian → advisors → clients → accounts → holdings).

---

## Trade-offs vs single-custodian

| Pros | Cons |
|------|------|
| Total isolation: no noisy neighbor | More infrastructure to manage (N×2 fleets) |
| Independent scaling per custodian | Configuration complexity (per-custodian env vars) |
| Failure blast radius contained | More Docker services / K8s deployments |
| Per-custodian maintenance windows | Ops console needs custodian-aware UI |
| Easier custodian offboarding (drop tables) | Schema changes may need N migrations |
| Clear cost attribution per custodian | Shared portfolio still a write bottleneck |

**When to prefer multi-custodian isolation:**
- Multiple custodians with significantly different feed volumes or SLAs
- Regulatory requirement for data isolation
- Need to scale or maintain custodians independently
- Custodian-specific pricing / cost attribution

**When to keep single-custodian:**
- Single custodian or uniform small volumes
- Simpler ops story (fewer moving parts)
- Demo / POC phase before multi-tenant requirements

---

## Migration path from single to multi-custodian

1. **Add `custodian_id`** to `ops.webhook_event` (default to `'default'` for existing rows).
2. **Create per-custodian outbox tables** or partition the existing table.
3. **Deploy custodian-scoped stagers** alongside existing shared stagers; gradually shift traffic.
4. **Deploy custodian-scoped ETL** alongside existing; migrate outbox rows or let new feeds route to new tables.
5. **Update ops console** to filter by custodian.
6. **Decommission shared stagers/ETL** once all custodians are on isolated fleets.

---

## Summary

| Aspect | Single-custodian | Multi-custodian |
|--------|------------------|-----------------|
| Landing zone | Shared | Per-custodian |
| Staging zone | Shared | Per-custodian |
| Outbox | Single table | Per-custodian tables or partitions |
| Stager fleet | Shared pool | Per-custodian fleet |
| ETL fleet | Shared pool | Per-custodian fleet |
| Scaling | Uniform | Independent per custodian |
| Failure isolation | Shared | Contained per custodian |
| Complexity | Lower | Higher |

Multi-custodian isolation trades operational complexity for **total storage and compute isolation**, enabling independent scaling, failure containment, and clean custodian boundaries — essential for a production multi-tenant wealth platform.
