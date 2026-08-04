# ingest-api

Spring Boot **4.1.0** webhook receiver. Confines `absolute_path` to the landing root, verifies the feed zip checksum, then persists an `ACCEPTED` row to **`ops.webhook_event`** on **`farther`**.

| | |
|---|---|
| Health | http://localhost:8080/actuator/health |
| Metrics | http://localhost:8080/actuator/prometheus (Micrometer; no auth) |
| Auth | OAuth2 resource server (JWT); realm role `admin` |
| UI | No |
| DB | `farther` (`ops.*`) |

## Contract

```http
POST /webhooks/v1/feeds/client-portfolio
Authorization: Bearer <access_token>
Content-Type: application/json
```

Body includes `event_id`, `feed.absolute_path`, `feed.checksum`, `feed.checksum_algorithm` (`SHA-256`).

| Outcome | HTTP | Notes |
|---|---|---|
| Checksum match + persist | `202` | `status=accepted` |
| Path outside landing root | `400` | rejected; no DB write |
| Zip larger than `INGEST_MAX_ZIP_BYTES` (default 10 MiB) | `413` | rejected; no DB write |
| Checksum mismatch | `422` | rejected; no DB write |
| Missing / unreadable file | `400` | rejected |
| Duplicate `absolute_path` | `400` | already registered |
| Duplicate `event_id` (same path) | `202` | idempotent accept (at-least-once retry) |
| Duplicate `event_id` (different path) | `400` | rejected |
| Unsupported algorithm | `400` | lists accepted values |

Landing dir: `INGEST_LANDING_DIR` (default `/farther-feed/landing`). Max zip size: `INGEST_MAX_ZIP_BYTES` (default `10485760` / 10 MiB). Compose mounts landing **read-only**.

DB writes use Resilience4j retry (same defaults as stager/etl). Integrity violations (duplicates) are not retried.

## Local tests

```bash
cd ingest-api
mvn verify   # JaCoCo ≥ 80%
# Optional mutation testing:
mvn org.pitest:pitest-maven:mutationCoverage
```

CI: [`.github/workflows/ingest-api.yml`](../.github/workflows/ingest-api.yml).
