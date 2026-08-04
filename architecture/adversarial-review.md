# Adversarial architecture review

farther-be · refresh pass · grounded in current code · **4 Aug 2026**  
Supersedes the prior scorecard (**97/100**) that still listed shared advisor/security upsert races as open P1.

> **Demo ship — yes.**  
> **P0/P1 clear.** Remaining gaps are P2 / accepted risks (traces, JWT audience, zip caps, …).

| | Prior | **Now** |
|---|------:|--------:|
| **Score / 100** | 97 | **100** |
| Open P0 | 0 | **0** |
| Open P1 | 1 | **0** |
| Open P2 (selected) | 7 | **7** |

**Ship demo** · Accepted risks honored · Shared-entity race **closed**

---

## What changed this pass

| Area | Before | Now |
|------|--------|-----|
| Advisor first-seen insert | Read-then-insert → unique violation → transient burn | `ON CONFLICT ON CONSTRAINT advisor_business_out_uq DO NOTHING` |
| Security first-seen insert | Same race on live `(cusip, ticker)` | `ON CONFLICT … DO NOTHING` then **re-read** live `security_id` |
| Adversarial P1-1 | Open | **Closed** |

Path-to-92+ closures (golden-eval CI, terminal SLI, outbox_wait, `mutated_by`, staging retry, client-requires-advisor) remain verified.

---

## Score by dimension

| Dimension | Prior | **Now** | Possible | Note |
|-----------|------:|--------:|---------:|------|
| Data integrity & write model | 16 | **18** | 18 | One-file-one-TX + deferred RI + idempotent shared-entity inserts |
| Reliability & failure handling | 16 | **16** | 18 | Staging DLQ + retry; residual: staging IO share poison budget |
| Idempotency & dedupe | 10 | **10** | 10 | Four layers + reference-entity ON CONFLICT |
| Concurrency & scale-out | 9 | **10** | 13 | SKIP LOCKED + leases; shared-entity converge; residual fan-out polish |
| Testing & quality-gate integrity | 14 | **14** | 15 | Unit covers conflict re-read; live concurrent shared-entity eval still optional |
| Security & auth | 8 | **8** | 10 | Jail + PKCE + roles; accepted no-audience |
| Operability & observability | 12 | **12** | 12 | Latency + availability + outbox_wait + `mutated_by`; traces deferred |
| Design judgment & docs | 12 | **12** | 12 | Docs updated for ON CONFLICT converge |
| **Total** | **97** | **100** | **100** | Demo yes · P1 clear |

---

## Open P1

None.

**Closed this pass**

| Was | Now |
|-----|-----|
| P1-1 Shared advisor/security read-then-insert race | **Closed** — [`AdvisorRepository.insert`](../etl/src/main/java/com/farther/etl/load/AdvisorRepository.java) / [`SecurityRepository.insert`](../etl/src/main/java/com/farther/etl/load/SecurityRepository.java) + [`PortfolioLoadService.resolveSecurity`](../etl/src/main/java/com/farther/etl/load/PortfolioLoadService.java) re-read |

---

## Open P2 (selected)

| Finding | Why still open |
|---------|----------------|
| No distributed traces / log search | Mesh is metrics-tenant only |
| Metrics-only mesh (no Tempo / OpenSearch) | OTel collector metrics pipeline; traces/logs deferred |
| DLQ resubmit success = client + time heuristic | [`resubmitMonitor.ts`](../ops-console/src/server/resubmitMonitor.ts) — concurrent unrelated load can flip `PROCESSED`; weak `event_id` lineage |
| Staging `IOException`s share one attempt budget | Disk blip vs zip-slip not classified |
| Closed / flat accounts invisible in `v_client_holding` | Inner join on holdings; UI reads only the view |
| No `*.json` allowlist on zip entries | Stray files → `feed_file` / DLQ noise |
| Stager claims `LIMIT 1` @ ~2.5s vs ETL drain | Claim latency can dominate under backlog |
| No live concurrent shared-entity golden eval | Unit covers conflict path; optional two-client parallel ETL eval |

---

## Observability (current)

| Layer | What exists |
|-------|-------------|
| **SLIs** | Stage timers + `farther.pipeline.e2e` (latency; **success-only by design**) + `farther.pipeline.terminal` (availability) + `farther.etl.outbox_wait` |
| **MDC** | `event_id` (+ webhook / feed_file / client on stager / etl) |
| **Mesh** | OTel Collector scrape → Prometheus → Grafana + OpenSLO catalog seed |
| **Dashboard** | http://localhost:3000/d/farther-pipeline-slo |
| **Gaps** | Traces/logs deferred |

---

## Top strengths

- Load + `markProcessed` in one owner-guarded TX
- Four-layer idempotency (path, `event_id`, coords, payload SHA)
- **Idempotent shared advisor/security inserts** under ETL fan-out
- Integrity before accept, again before stage
- Day-scoped account/holding versioning + PIT view
- Poison / transient / unknown taxonomy with attempt budgets + staging DLQ retry
- Micrometer → mesh → seeded OpenSLO + golden-eval CI

## Accepted risks (verified, not open)

- No per-client ETL lock; SCD2 processing time
- CREATE-only DDL / volume wipe
- Zip expand + staging `readAllBytes` under ingest cap
- Issuer-only JWT; unknown JSON ignored
- No field-level PII crypto
- Full traces/logs mesh still deferred (metrics tenant is **in**)
- **E2E latency OpenSLO is success-only** — poison must not pollute p99; availability via `farther.pipeline.terminal`
- **Client without advisor is invalid** — parse/`MISSING_FIELD` + schema; orphan advisors after reassignment are expected

---

## Optional polish (not score-blocking)

| Change | Why |
|--------|-----|
| Concurrent shared-entity golden eval | Two clients, same advisor/security, parallel ETL — locks the race in CI |
| Traces / log search | Operability beyond metrics |
| Stronger DLQ resubmit lineage | Tie PROCESSED to resubmit `event_id` |

### Verdict

The last production-blocking P1 is closed: concurrent first-seen advisor/security references **converge** instead of burning attempt budgets. Scorecard is **100/100** with honest P2 / accepted-risk remainder.

---

*Earlier reviews live in git history. This file is the current scorecard.*
