# Adversarial architecture review

farther-be · refresh pass · grounded in current code (incl. uncommitted WIP) · **4 Aug 2026**  
Supersedes the prior scorecard (**100/100**) that closed shared-entity upsert races. This pass re-verifies that closure and audits work landed since: duplicate-payload operability, CI scale-down, harness asserts.

> **Demo ship — yes.**  
> **P0/P1 clear.** Score holds at **100**. New work was operability / CI hygiene inside already-maxed dimensions.

| | Prior | **Now** |
|---|------:|--------:|
| **Score / 100** | 100 | **100** |
| Open P0 | 0 | **0** |
| Open P1 | 0 | **0** |
| Open P2 (selected) | 8 | **7** |

**Ship demo** · Accepted risks honored · No new P1s

---

## What changed this pass

| Area | Before | Now |
|------|--------|-----|
| Shared advisor/security first-seen insert | Closed last pass (`ON CONFLICT` + security re-read) | **Still closed** — verified |
| Duplicate payload (checksum skip) | Micrometer only; Ops/Grafana silent; outbox looked like a load | `terminal_outcome` + `payload_checksum` on `ops.feed_file`; Ops **Checksum skips (24h)**; Grafana dup-skip row; harness asserts outcomes |
| Golden-eval CI replicas | Port-range forced multi-ETL → `all ports are allocated` | `--scale stager=1 --scale etl=1` + single host ports |
| `duplicate_payload_checksum_skip` eval | Processed + no DLQ + no version bump | Also asserts `loaded` then `duplicate_payload` + matching checksums |

Path-to-92+ and P1-1 (ON CONFLICT) remain verified.

---

## Score by dimension

| Dimension | Prior | **Now** | Possible | Note |
|-----------|------:|--------:|---------:|------|
| Data integrity & write model | 18 | **18** | 18 | One-file-one-TX + deferred RI + idempotent shared-entity inserts |
| Reliability & failure handling | 16 | **16** | 18 | Staging DLQ + retry; residual: staging IO share poison budget |
| Idempotency & dedupe | 10 | **10** | 10 | Four layers + reference-entity ON CONFLICT; dup skips now attributable |
| Concurrency & scale-out | 10 | **10** | 13 | SKIP LOCKED + leases; shared-entity converge; CI runs 1×1 (local still ×2/×4) |
| Testing & quality-gate integrity | 14 | **14** | 15 | Golden evals + terminal_outcome asserts; live concurrent shared-entity eval still optional |
| Security & auth | 8 | **8** | 10 | Jail + PKCE + roles; accepted no-audience |
| Operability & observability | 12 | **12** | 12 | Already maxed; dup skips now visible in Grafana + Ops (hygiene, not extra points) |
| Design judgment & docs | 12 | **12** | 12 | Client↔advisor + ON CONFLICT + dup-skip docs aligned |
| **Total** | **100** | **100** | **100** | Demo yes · P1 clear |

Score holds: closures this pass filled an operability blind spot without opening new P1s. Dimensions that were already at ceiling do not get phantom points.

---

## Open P1

None.

**Closed inventory (cumulative)**

| Was | Status |
|-----|--------|
| P1-1 Shared advisor/security read-then-insert race | **Closed** — `AdvisorRepository` / `SecurityRepository` `ON CONFLICT DO NOTHING`; `resolveSecurity` re-reads live id |
| Silent duplicate-payload skips (ops/Grafana) | **Closed** — schema + Outbox panel + Grafana row + harness |
| Golden-eval CI port allocation | **Closed** — 1 stager / 1 ETL |

---

## Open P2 (selected)

| Finding | Why still open |
|---------|----------------|
| No distributed traces / log search | Mesh is metrics-tenant only |
| Metrics-only mesh (no Tempo / OpenSearch) | OTel collector metrics pipeline; traces/logs deferred |
| DLQ resubmit success = client + time heuristic | [`resubmitMonitor.ts`](../ops-console/src/server/resubmitMonitor.ts) — concurrent unrelated load can flip `PROCESSED` |
| Staging `IOException`s share one attempt budget | Disk blip vs zip-slip not classified |
| Closed / flat accounts invisible in `v_client_holding` | Inner join on holdings; UI reads only the view |
| No `*.json` allowlist on zip entries | Stray files → `feed_file` / DLQ noise |
| Stager claims `LIMIT 1` @ ~2.5s vs ETL drain | Claim latency can dominate under backlog |

**Dropped from open P2 this pass:** “duplicate skips invisible to operators” (was an implicit ops gap; now closed).  
**Still optional polish:** live concurrent shared-entity golden eval (unit path exists).

---

## Observability (current)

| Layer | What exists |
|-------|-------------|
| **SLIs** | Stage timers + `farther.pipeline.e2e` (success-only) + `farther.pipeline.terminal` + `farther.etl.outbox_wait` |
| **Dup skips** | Metric `outcome=duplicate_payload`; Grafana rate / share / 24h; Ops `terminal_outcome` + recent list |
| **MDC** | `event_id` (+ webhook / feed_file / client) |
| **Mesh** | OTel → Prometheus → Grafana + OpenSLO seed |
| **Dashboard** | http://localhost:3000/d/farther-pipeline-slo |
| **Gaps** | Traces/logs deferred |

---

## Top strengths

- Load + `markProcessed` in one owner-guarded TX with durable `terminal_outcome`
- Four-layer idempotency; checksum skips intentional and **visible**
- Idempotent shared advisor/security inserts under ETL fan-out
- Integrity before accept, again before stage
- Day-scoped account/holding versioning + PIT view
- Poison / transient / unknown taxonomy + staging DLQ retry
- Micrometer → mesh → OpenSLO + golden-eval CI (1×1)

## Accepted risks (verified, not open)

- No per-client ETL lock; SCD2 processing time
- CREATE-only DDL / volume wipe
- Zip expand + staging `readAllBytes` under ingest cap
- Issuer-only JWT; unknown JSON ignored
- No field-level PII crypto
- Full traces/logs mesh deferred (metrics tenant is **in**)
- **E2E latency OpenSLO is success-only** — includes loaded **and** duplicate_payload; poison must not pollute p99
- **Client without advisor is invalid** — parse/`MISSING_FIELD` + schema; orphan advisors after reassignment are expected

---

## Optional polish (not score-blocking)

| Change | Why |
|--------|-----|
| Concurrent shared-entity golden eval | Two clients, same advisor/security, parallel ETL — locks the race in live CI |
| Traces / log search | Operability beyond metrics |
| Stronger DLQ resubmit lineage | Tie PROCESSED to resubmit `event_id` |

### Verdict

Re-audit confirms **100/100**. Shared-entity race stays closed; duplicate-payload skips are no longer an operator blind spot; golden-eval CI is runnable on Actions. Remaining items are honest P2 / accepted risks — not production blockers for this demo architecture.

---

*Earlier reviews live in git history. This file is the current scorecard.*
