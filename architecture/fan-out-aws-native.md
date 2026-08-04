# Fan-out design — AWS native

**Status:** conceptual target architecture (not what `docker-compose` runs today).  
**Companion:** [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) (current on-box pipeline), [fan-out-kafka-on-prem.md](fan-out-kafka-on-prem.md) (CDC + Kafka on-prem).

This page sketches an **AWS-native** fan-out for the same product goal: accept a client portfolio feed zip, expand it, load a versioned portfolio book. Object storage and Lambda replace shared disks, stager daemons, and outbox pollers.

---

## Why AWS-native?

| On-box / compose demo | AWS native |
|----------------------|------------|
| Shared landing + staging volumes | S3 buckets (durable, scalable) |
| Long-running stager / ETL JVMs | Lambda (event-driven, scale to zero) |
| Postgres outbox + poll or Kafka CDC | S3 events + parallel Lambda invokes |
| Ops SSH / compose ps | CloudWatch, DLQ queues, object inventory |

**Invariant we keep:** one durable hand-off per stage, idempotent loads, portfolio DB as the write model for holdings.

---

## Conceptual flow (scaled down)

```mermaid
flowchart LR
  P[Producer] --> L[Landing S3 bucket]
  L --> Z[Lambda]
  Z --> S[Staging S3 bucket]
  S --> E[ETL Lambda ×N]
  E --> DB[(Portfolio DB)]
```

```
Producer → Landing S3 bucket → Lambda → Staging S3 bucket → ETL Lambda ×N → Portfolio DB
```

**Read left to right:**

1. **Producer** — uploads the feed zip (or is granted a presigned URL) into the **landing S3 bucket**.
2. **Landing S3 bucket** — object-created event is the “webhook” (no separate ingest HTTP hop required).
3. **Lambda** — stager analogue: validates size/checksum (as configured), safely unzips, writes client JSON objects into the **staging S3 bucket** (one object per client file, or a prefix per zip).
4. **Staging S3 bucket** — each new object (or a manifest) triggers ETL work.
5. **ETL Lambda ×N** — parallel invocations process client files (SQS fan-out, S3 batch, or Step Functions map). Each load writes versioned rows to the portfolio database.
6. **Portfolio DB** — managed Postgres (e.g. RDS / Aurora) with the same logical `portfolio.*` model; UI reads as-of views.

Auth for producers can be IAM, Cognito, or API Gateway in front of a small “register upload” API — analogous to today’s Keycloak-secured webhook.

---

## How the pieces fit

### Landing S3 bucket

- Bucket policy: only trusted producers (or a thin API that mints uploads).
- Object key convention e.g. `feeds/client-portfolio-{timestamp}.zip`.
- Optional: S3 Object Lock / versioning for audit.
- **Producer → Landing S3 bucket → Lambda** is the entry path (S3 event replaces the HTTP webhook).

### Lambda (unzip / stage)

- Trigger: `s3:ObjectCreated:*` on the landing bucket (or SQS buffering for backlog).
- Responsibilities mirror **stager**: integrity checks, zip-slip safe extract, write staging objects, record metadata (DynamoDB or RDS ops tables).
- Failure → SQS/SNS DLQ + ops-visible error row; do not partial-write portfolio.

### Staging S3 bucket

- Keys e.g. `staging/{zip-id}/{client_id}.json`.
- Each object create enqueues **one ETL unit of work** (SQS message with bucket/key/checksum).

### ETL Lambda (parallelism N)

- Trigger: SQS with configured concurrency / reserved concurrency = **N** (or Step Functions `Map` with max concurrency).
- Read JSON from staging, validate (`total_value`, account snapshot rules), upsert versioned portfolio rows.
- Idempotency: content hash (cf. `feed_payload_applied`) in DynamoDB/RDS so redelivery does not bump versions twice.
- Success / poison outcomes written to ops tables or EventBridge for the console.

### Portfolio DB

- Same CQRS idea: writers are ETL only; Portfolio UI (or AppSync/API) reads `v_client_holding`-style views.
- Connection strategy: RDS Proxy recommended under high Lambda concurrency.

---

## Scaling model

```
                              Lambda
Producer → Landing S3 bucket ──►        ──► Staging S3 bucket ──► SQS ──► ETL λ ×N ──► Portfolio DB
                              (1 zip)                         (1 msg / client file)
```

- **Landing S3 bucket → Lambda:** scales with zip arrival rate (usually low).
- **Staging → ETL:** scales with **client files per zip × zips**; raise SQS consumers / Lambda concurrency.
- No shared landing disk; no `SKIP LOCKED` batch sizing on the hot path.

---

## Trade-offs vs on-box / Kafka designs

| Pros | Cons |
|------|------|
| Minimal servers; natural burst scale | Cold starts / payload size limits on Lambda |
| S3 as durable landing + staging | Cross-service observability (X-Ray, logs) required |
| Easy parallelism per client file | VPC + RDS Proxy needed for DB access |
| Fits AWS-centric Farther estates | Local `docker compose` parity is approximate |

**When to prefer this:** AWS-first deployment, spiky feed volume, desire to avoid Kafka ops.  
**When to prefer Kafka CDC:** existing on-prem Kafka, long-running JVM ETL, or very large files that outgrow Lambda limits (then use Fargate/ECS workers on the same S3 layout).

---

## Mapping to today’s repo

| Today | AWS native analogue |
|-------|---------------------|
| Landing volume + webhook | Landing S3 bucket + ObjectCreated → Lambda |
| `stager` | Lambda → staging S3 bucket |
| `ops.feed_file` outbox | Staging objects + SQS (metadata in DynamoDB/RDS) |
| `etl` poller ×4 | ETL Lambda concurrency N |
| `farther.portfolio.*` | RDS/Aurora portfolio schema |
| Harness generate zip | Producer upload / presigned PUT |
| Ops console lag | CloudWatch + ops tables / DLQ queues |

This document is design-only; the running stack remains the compose pipeline until deliberately migrated.
