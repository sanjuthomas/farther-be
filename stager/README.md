# stager

Spring Boot **4.1.0** worker that claims `ACCEPTED` webhooks, unzips feeds, and records `ops.feed_file` coordinates.

| | |
|---|---|
| Health | http://localhost:8090 and http://localhost:8091 (`/actuator/health`) |
| Replicas | **2** (1 CPU / 1GiB each) |
| UI | No |
| DB | `farther_ops` |

## Flow

1. Poll `ops.webhook_event` where `status = ACCEPTED`
2. Claim one row (`FOR UPDATE SKIP LOCKED` → `PROCESSING` + `owner`)
3. Unzip to `/farther-feed/staging/{zip-file-name}/` (replaces prior extract dir)
4. In one TX: insert `ops.feed_file` rows + mark `PROCESSED`
5. Unzip failures: increment `attempt_count`; after **3** → terminal `FAILED`
6. DB completion failures: Resilience4j retry; on exhaustion release to `ACCEPTED` (does not burn unzip attempts)
7. Stale-claim sweeper (every **5 min**): `PROCESSING` rows with `claimed_at` older than **5 min** → `ACCEPTED` (clears owner; does not bump `attempt_count`)

Instance id: `STAGER_INSTANCE_ID` or container hostname. Bind mounts: landing (ro) + staging (rw). Scheduling pool size **2** so the sweeper is not blocked by a hung poll tick.

## Local tests

```bash
cd stager
mvn verify
mvn org.pitest:pitest-maven:mutationCoverage
```

CI: [`.github/workflows/stager.yml`](../.github/workflows/stager.yml).
