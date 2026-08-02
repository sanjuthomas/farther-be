# etl

Spring Boot **4.1.0** (+ Lombok) consumer that loads staging JSON into versioned `farther.portfolio.*` tables.

| | |
|---|---|
| Health | http://localhost:8086–8089 `/actuator/health` (one port per replica) |
| Replicas | **4** |
| UI | No |
| DB | `farther` |
| Kafka | topic `portfolio`, group `farther-etl` |
| Ack | Manual — `enable-auto-commit=false`; `ack.acknowledge()` only after successful load |

## Flow

1. Consume feed-file coordinates (`absolute_path`, `client_id`, …)
2. Parse staging JSON; validate account `total_value` ≈ cash + holdings (±0.02)
3. In **one transaction**: upsert advisor → client → securities (by CUSIP) → accounts → holdings
4. Per account, close current holdings **absent** from the feed (`out = now`, no insert) — full sell-off / dropped position
5. Versioning for present entities: close current (`out = now`), insert next `version_number` (always a new version in v1)
6. On success: acknowledge offset. On failure: throw → Kafka redelivery

DB access uses Resilience4j retry (same defaults as ingest/stager). Staging mount is read-only.

## Local tests

```bash
cd etl
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```

CI: [`.github/workflows/etl.yml`](../.github/workflows/etl.yml).
