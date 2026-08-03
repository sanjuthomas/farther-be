# etl

Spring Boot **4.1.0** (+ Lombok) consumer that loads staging JSON into versioned `farther.portfolio.*` tables.

| | |
|---|---|
| Health | http://localhost:8086–8089 `/actuator/health` (one port per replica) |
| Replicas | **4** |
| UI | No |
| DB | `farther` (portfolio) + `farther_ops` (DLQ writes) |
| Kafka | topic `portfolio`, group `farther-etl` |
| Ack | Manual — ack only after successful load **or** successful `ops.feed_dlq` insert |

## Flow

1. Consume feed-file coordinates (`absolute_path`, `client_id`, …)
2. Parse staging JSON; validate account `total_value` ≈ sum(holdings) (±0.02) with cash as a CASH holding; reject `CLOSED` with holdings
3. In **one transaction**: upsert advisor → client → securities (by CUSIP) → accounts → holdings
4. Per account, close current holdings **absent** from the feed (`out = now`, no insert) — full sell-off / dropped position
5. Versioning for present entities: close current (`out = now`), insert next `version_number` (always a new version in v1)
6. On success: acknowledge offset
7. On **poison** data: insert `ops.feed_dlq` (payload + reason) then ack — never silent-skip without DLQ
8. On **transient** DB/version conflict: retry (Resilience4j + Kafka); do not DLQ
9. On **unknown**: retry `ETL_UNKNOWN_RETRY_MAX_ATTEMPTS` times (default 3) then DLQ via Kafka recoverer

DB access uses Resilience4j retry (same defaults as ingest/stager). Staging mount is read-only.

## Local tests

```bash
cd etl
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```

CI: [`.github/workflows/etl.yml`](../.github/workflows/etl.yml).
