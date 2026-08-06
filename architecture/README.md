# Architecture notes

Design docs and conceptual fan-out designs beyond the running `docker-compose` demo (Postgres outbox poll). Pipeline overview: [README.md](../README.md). Agent guide: [AGENTS.md](../AGENTS.md).

| Doc | Idea |
|-----|------|
| [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) | Why/how of the running pipeline (dual-write ban, DLQ, versioning, fan-out, CQRS, …) |
| [data-flow.md](data-flow.md) | Detailed end-to-end compose data flow (ports, volumes, ops tables) |
| [DEMO_SCREENPLAY.md](DEMO_SCREENPLAY.md) | Kap-ready demo script for Farther walkthrough |
| [fan-out-kafka-on-prem.md](fan-out-kafka-on-prem.md) | Ingest → stager → outbox → CDC → Kafka → ETL (on-prem style) |
| [fan-out-aws-native.md](fan-out-aws-native.md) | Producer → Landing S3 bucket → Lambda → Staging S3 → ETL Lambda ×N → Portfolio DB |
| [multi-custodian-scale-out.md](multi-custodian-scale-out.md) | Per-custodian isolation (landing, staging, outbox, stager, ETL) for multi-tenant scale-out |
| [adversarial-review.md](adversarial-review.md) | Final architecture score (**100/100**) — GitHub-readable |
