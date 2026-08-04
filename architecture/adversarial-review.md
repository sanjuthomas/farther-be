# Adversarial architecture review

farther-be · refresh pass · grounded in current code · **4 Aug 2026**  
Supersedes the prior scorecard (**97/100**) written after Path-to-92+ landed. This pass re-verifies those closures and re-scores from scratch.

> **Demo ship — yes.** Mesh, staging retry, golden-eval CI, and DLQ ops are real.  
> **Production ship — still no.** Shared advisor/security upsert races remain the material P1.

| | Prior (this week) | **Now** |
|---|------:|--------:|
| **Score / 100** | 97 | **97** |
| Open P0 | 0 | **0** |
| Open P1 | 1 | **1** |
| Open P2 (selected) | 7 | **7** |

**Ship demo** · **Do not ship production** · Accepted risks honored · No new P1s · No regressions

---

## What this pass verified (closed inventory)

Path-to-92+ items and earlier ops gaps remain **closed** with live code evidence:

| Item | Evidence |
|------|----------|
| Golden-eval CI from scratch | [`.github/workflows/golden-evals.yml`](../.github/workflows/golden-evals.yml) — compose up pipeline, health wait, `app.evals.cli` integration + DLQ, tear-down `-v` |
| Availability SLI | `farther.pipeline.terminal` in [`EtlMetrics`](../etl/src/main/java/com/farther/etl/observability/EtlMetrics.java); OpenSLO seed + Grafana |
| Success-only latency E2E | `farther.pipeline.e2e` on load / duplicate skip only — **accepted** (poison must not pollute p99) |
| Outbox wait stage | `farther.etl.outbox_wait` from `ops.feed_file.recorded_at` |
| DLQ actor attribution | `ops.feed_dlq.mutated_by` on repair / resubmit / requeue / retry-staging |
| Staging terminal retry | `STAGING_FAILED` DLQ + `POST /api/dlq/:id/retry-staging` |
| Client requires advisor | Feed parse `MISSING_FIELD`; `client.advisor_id NOT NULL` + `client_requires_current_advisor`; documented in DESIGN_DECISIONS §12, postgres README, assumptions |

**Not closed:** P1-1 shared-entity upsert race (below).

---

## Score by dimension

| Dimension | Prior | **Now** | Possible | Note |
|-----------|------:|--------:|---------:|------|
| Data integrity & write model | 16 | **16** | 18 | One-file-one-TX + deferred RI; advisor/security race unchanged |
| Reliability & failure handling | 16 | **16** | 18 | Staging DLQ + retry; residual: staging IO share poison budget |
| Idempotency & dedupe | 10 | **10** | 10 | Four layers complete |
| Concurrency & scale-out | 9 | **9** | 13 | SKIP LOCKED + leases; reference-entity contention is the production cap |
| Testing & quality-gate integrity | 14 | **14** | 15 | Unit gates + golden-evals CI; −1 for no dedicated concurrent shared-entity eval |
| Security & auth | 8 | **8** | 10 | Jail + PKCE + roles; accepted no-audience |
| Operability & observability | 12 | **12** | 12 | Latency + availability + outbox_wait + `mutated_by`; traces deferred |
| Design judgment & docs | 12 | **12** | 12 | Already maxed; client↔advisor asymmetry now explicit (hygiene, not extra points) |
| **Total** | **97** | **97** | **100** | Demo yes · production no |

Score holds: nothing material closed since the last 97, and no new P1/regression found.

---

## Open P1 (1)

| ID | Finding | Evidence |
|----|---------|----------|
| **P1-1** | Shared advisor/security insert is still **read-then-insert** (no `ON CONFLICT`) — concurrent ETL workers can hit unique violations, burn `attempt_count`, and land valid feeds in `TRANSIENT_EXHAUSTED` | [`PortfolioLoadService.upsertAdvisor`](../etl/src/main/java/com/farther/etl/load/PortfolioLoadService.java) / `resolveSecurity`; uniques on live advisor / `(cusip, ticker)`; classifier treats unique as transient |

**Race shape:** worker A and B both see “no live row” → both `INSERT` → one wins, one gets `23505` → transient burn → after budget, DLQ on a **correct** feed. Ops can requeue, but production load with shared advisors/securities will see this under fan-out (etl ×4). Outside the accepted “no per-`client_id` lock” risk — advisors/securities are shared across clients by construction.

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

No prior P2 closed this pass; none promoted to P1.

---

## Observability (current)

| Layer | What exists |
|-------|-------------|
| **SLIs** | Stage timers + `farther.pipeline.e2e` (latency; **success-only by design**) + `farther.pipeline.terminal` (availability) + `farther.etl.outbox_wait` |
| **MDC** | `event_id` (+ webhook / feed_file / client on stager / etl) |
| **Mesh** | OTel Collector scrape → Prometheus → Grafana + OpenSLO catalog seed |
| **Dashboard** | http://localhost:3000/d/farther-pipeline-slo — budget/burn, stage means (incl. outbox wait), terminal success ratio |
| **Gaps** | Shared-entity upsert races; traces/logs deferred |

---

## Top strengths

- Load + `markProcessed` in one owner-guarded TX
- Four-layer idempotency (path, `event_id`, coords, payload SHA)
- Integrity before accept, again before stage
- Day-scoped account/holding versioning + PIT view
- Poison / transient / unknown taxonomy with attempt budgets + staging DLQ retry
- **Micrometer → mesh → seeded OpenSLO** for the 30s E2E objective + availability companion
- Golden evals boot the live pipeline in CI
- Docs aligned: fan-out targets, screenplay, client↔advisor asymmetry, success-only latency rationale

## Accepted risks (verified, not open)

- No per-client ETL lock; SCD2 processing time
- CREATE-only DDL / volume wipe
- Zip expand + staging `readAllBytes` under ingest cap
- Issuer-only JWT; unknown JSON ignored
- No field-level PII crypto
- Full traces/logs mesh still deferred (metrics tenant is **in**)
- **E2E latency OpenSLO is success-only** — `farther.pipeline.e2e` records loaded / duplicate-payload skip only. Poison and exhausted paths must **not** enter the latency histogram. Durable failures tracked via `farther.pipeline.terminal` + availability OpenSLO.
- **Client without advisor is invalid** — parse/`MISSING_FIELD` + schema; orphan advisors after reassignment are expected (not a defect).

---

## Path to 100

| Change | Score Δ | Effort (eng-days) | Status |
|--------|------:|------------------:|--------|
| `ON CONFLICT DO NOTHING` + re-read (or advisory lock) for advisor + security upserts | **+3** | 1–2 | **Open — only remaining P1** |
| Concurrent shared-entity golden eval (two clients, same advisor/security, parallel ETL) | +1 | 0.5–1 | Optional polish after P1-1 |
| Traces / log search | — | multi-day | Deferred (accepted); does not change demo ship call |

Fix P1-1 → **~100** with honest remaining gaps (traces/logs, resubmit heuristic, view gaps) kept as P2 / accepted.

### Verdict

Closures from Path-to-92+ **hold under re-audit**. The architecture is demo-ready and CI-gated. The production score cap is unchanged: **shared reference-entity races under ETL fan-out**. Fix that before calling this production-shippable.

---

*Earlier reviews (82 → 97) live in git history. This file is the current scorecard.*
