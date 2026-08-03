# stager

Spring Boot **4.1.0** worker that claims `ACCEPTED` webhooks, unzips feeds, records `ops.feed_file` coordinates, and **publishes** unpublished rows to Kafka.

| | |
|---|---|
| Health | http://localhost:8090 and http://localhost:8091 (`/actuator/health`) |
| Replicas | **2** (1 CPU / 1GiB each) |
| UI | No |
| DB | `farther_ops` |

## Flow

1. Poll `ops.webhook_event` where `status = ACCEPTED`
2. Claim one row (`FOR UPDATE SKIP LOCKED` → `PROCESSING` + `owner`)
3. Jail `absolute_path` under landing root; re-verify stored SHA-256
4. Unzip to `/farther-feed/staging/{zip-file-name}/` (replaces prior extract dir)
5. In one TX: insert `ops.feed_file` rows (`published_at` NULL) + mark `PROCESSED`
6. Publisher (separate tick): lock unpublished `feed_file` (`SKIP LOCKED`) → produce to `portfolio` → set `published_at`
7. Unzip/checksum failures: increment `attempt_count`; after **3** → terminal `FAILED`
8. DB completion failures: Resilience4j retry; on exhaustion release to `ACCEPTED` (does not burn unzip attempts)
9. Stale-claim sweeper (every **5 min**): `PROCESSING` rows with `claimed_at` older than **5 min** → `ACCEPTED`

Instance id: `STAGER_INSTANCE_ID` or container hostname. Bind mounts: landing (ro) + staging (rw). Scheduling pool size **3** (poller + publisher + sweeper).

## Local tests

```bash
cd stager
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```
