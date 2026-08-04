# etl

Spring Boot **4.1.0** (+ Lombok) worker that drains the `ops.feed_file` outbox and loads staging JSON into versioned `farther.portfolio.*` tables.

| | |
|---|---|
| Health | http://localhost:8086–8089 `/actuator/health` (one port per replica) |
| Metrics | `/actuator/prometheus` — `farther.etl.feed_file` + E2E `farther.pipeline.e2e` (mesh SLO) |
| Replicas | **4** |
| UI | No |
| DB | `farther` (`portfolio.*` + `ops.*`) |
| Outbox | soft-claim unprocessed `ops.feed_file` (`SKIP LOCKED`, batch default **50**, lease **60s**) |
| Mark done | set `processed_at` after successful load, duplicate payload skip, **or** successful `ops.feed_dlq` insert |

## Flow

1. Soft-claim a batch of unprocessed `feed_file` rows (`FOR UPDATE SKIP LOCKED`)
2. For each row: read staging bytes; SHA-256 → insert `ops.feed_payload_applied` in the load TX (duplicate checksum → mark processed, skip portfolio write)
3. Parse JSON; validate account `total_value` ≈ sum(holdings) (±0.02) with cash as a CASH holding; reject `CLOSED` with holdings; reject partial account feeds
4. In **one transaction** (with the checksum insert): upsert advisor → client → securities → accounts → holdings
5. Versioning: advisor/security insert-if-missing (`ON CONFLICT DO NOTHING`; security re-reads live `security_id` on conflict); client versions on attribute change; account/holding always append a new `(as_of_date, version_number)`
6. On success: set `processed_at` (clear soft claim)
7. On **poison** data: insert `ops.feed_dlq` (payload + reason) then set `processed_at` — never silent-skip without DLQ
8. On **transient** DB/version conflict: increment `attempt_count`, release claim (or `TRANSIENT_EXHAUSTED` DLQ + mark processed when budget exhausted). Ops Console may **Requeue outbox** for that DLQ so ETL retries.
9. On **unknown**: retry `ETL_UNKNOWN_RETRY_MAX_ATTEMPTS` times (default 3) then DLQ and mark processed
10. Unexpected per-row failures release the claim and continue the batch (do not strand later claimed rows)

DB access uses Resilience4j retry (same defaults as ingest/stager). Soft-claim lease default **60s** (~2× E2E SLO); only the current row is heartbeated before load. Staging mount is read-only.

## Local tests

```bash
cd etl
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```

CI: [`.github/workflows/etl.yml`](../.github/workflows/etl.yml).
