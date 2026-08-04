# Observability Mesh (farther-be tenant)

Tenant stack beside the feed pipeline, following the [Observability Mesh](http://observabilitymesh.com/) practice and the [Petstore demo](https://github.com/sanjuthomas/observability-mesh-demo) compose pattern.

## What runs

| Service | Host port | Role |
|---------|-----------|------|
| OTel Collector | 4317 / 4318 / [8889](http://localhost:8889/metrics) | Scrapes ingest/stager/etl `/actuator/prometheus`; optional OTLP |
| Prometheus | [9092](http://localhost:9092) | TSDB + Sloth recording / burn-rate rules |
| Grafana | [3000](http://localhost:3000) | Dashboards (`admin` / `admin`, anonymous Viewer) |
| SLO author | [9090/ui](http://localhost:9090/ui/) | OpenSLO catalog UI |
| SLO provisioner | [9097/ui](http://localhost:9097/ui/) | Compiles Sloth rules → Prometheus reload |
| Catalog Postgres | 5434 | OpenSLO document store (app DB stays on **5433**) |

Included automatically from the root `docker-compose.yml` (`name: farther-be`).

## SLO (from assumptions.md)

> Feeds of **1,000 clients or fewer**, end-to-end (feed arrived → data available for query) under **30 seconds for 99%** of occasions, **rolling 30-day** window.

| OpenSLO | Meaning |
|---------|---------|
| SLI `farther-pipeline-e2e-30s` | `farther_pipeline_e2e_seconds` histogram: good = `le="30"`, total = count |

**Stage metrics** (Grafana “Stage latencies” mirrors harness `Load duration: … webhook=… stager=[claim=… process=…] portfolio=…`):

| Stage | Metric |
|-------|--------|
| webhook | `farther_ingest_webhook_seconds` |
| stager claim | `farther_stager_claim_seconds` (recorded_at → claim) |
| stager process | `farther_stager_process_seconds` (checksum/unzip/outbox) |
| portfolio | `farther_etl_feed_file_seconds` (per client file) |
| e2e | `farther_pipeline_e2e_seconds` |

`generate=` is harness-only and is not exported as a Java metric.
| SLO `farther-pipeline-e2e-30s-30d` | Service `farther-feed-pipeline`, target **0.99**, window **30d** rolling |

**SLI measurement:** each successful ETL completion (load or duplicate-payload skip) records duration from `ops.webhook_event.recorded_at` to now. That is the per-client “occasion” proxy for a ≤1k-client feed.

Seeds live in [`postgres/seed-slos.sql`](postgres/seed-slos.sql) (applied on first `slo-catalog` volume create). Reset with:

```bash
docker compose down
docker volume rm farther-be_slo-catalog-pg farther-be_prometheus-sloth-rules farther-be_prometheus-data farther-be_grafana-data
docker compose up -d
```

## Dashboards

Grafana folder **Farther**:

- [Farther pipeline SLO](http://localhost:3000/d/farther-pipeline-slo) — budget, burn, E2E p50/p99, ETL outcomes

## Out of scope (this tenant)

Full mesh logs (OpenSearch) and traces (Tempo) are not started here — metrics + OpenSLO catalog first. Extend with the platform bundle from [observability-mesh](https://github.com/sanjuthomas/observability-mesh) when needed.
