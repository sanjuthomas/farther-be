# stager

Spring Boot **4.1.0** worker that claims `ACCEPTED` webhooks, unzips feeds, and records unprocessed `ops.feed_file` coordinates for ETL.

| | |
|---|---|
| Health | http://localhost:8090 and http://localhost:8091 (`/actuator/health`) |
| Metrics | `/actuator/prometheus` on each replica (Micrometer `farther.stager.stage`) |
| Replicas | **2** (1 CPU / 1GiB each) |
| UI | No |
| DB | `farther` (`ops.*`) |

## Flow

1. Poll `ops.webhook_event` where `status = ACCEPTED`
2. Claim one row (`FOR UPDATE SKIP LOCKED` → `PROCESSING` + `owner`)
3. Jail `absolute_path` under landing root; re-verify stored SHA-256
4. Unzip to `/farther-feed/staging/{zip-file-name}/` (replaces prior extract dir)
5. In one TX: insert `ops.feed_file` rows (`processed_at` NULL) + mark `PROCESSED`
6. Unzip/checksum failures: increment `attempt_count`; after **3** → `ops.feed_dlq` (`STAGING_FAILED`) + webhook `FAILED` (ops may **Retry staging** → `ACCEPTED`)
7. DB completion failures: Resilience4j retry; on exhaustion release to `ACCEPTED` (does not burn unzip attempts)
8. Stale-claim sweeper (every **15s**): `PROCESSING` rows with `claimed_at` older than lease (**60s**) → `ACCEPTED`

Instance id: `STAGER_INSTANCE_ID` or container hostname. Bind mounts: landing (ro) + staging (rw). Scheduling pool size **2** (poller + sweeper).

## Local tests

```bash
cd stager
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```
