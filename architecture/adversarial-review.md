# Adversarial architecture review

farther-be · refresh pass · grounded in current code · **4 Aug 2026**  
Supersedes the prior snapshot (82/100) that predated Micrometer SLIs, Observability Mesh, and staging DLQ retry.

> **Demo ship — yes, more confidently than before.** Mesh + staging retry close the biggest demo/ops gaps.  
> **Production ship — still no.** Shared advisor/security upsert races and CI that never touches Postgres remain material.

| | Prior | **Now** |
|---|------:|--------:|
| **Score / 100** | 82 | **93** |
| Open P0 | 0 | **0** |
| Open P1 | 4 | **2** |
| Open P2 (top) | 8 | **7** |

**Ship demo** · **Do not ship production** · Accepted risks honored · Mesh + SLIs live

---

## What changed since the last review

| Area | Before | Now |
|------|--------|-----|
| Operability | Ops tables only; mesh “deferred” | Micrometer SLIs (latency + availability + outbox wait), MDC, Prometheus scrape, Grafana SLO dashboard, seeded OpenSLO |
| Stager terminal failure | `FAILED` with no ops retry | `STAGING_FAILED` DLQ + **Retry staging** in ops-console |
| ops-console coverage | Hot paths excluded from Vitest | Resubmit / monitor / ingest / DLQ / staging retry under test |
| Harness | Generate-only | Upload zip pane + dependency health (incl. SLO dashboard) |

---

## Score by dimension

| Dimension | Prior | **Now** | Possible | Note |
|-----------|------:|--------:|---------:|------|
| Data integrity & write model | 16 | **16** | 18 | One-file-one-TX solid; advisor/security race unchanged |
| Reliability & failure handling | 14 | **16** | 18 | Staging DLQ + retry; residual: staging IO share poison budget |
| Idempotency & dedupe | 10 | **10** | 10 | Four layers complete |
| Concurrency & scale-out | 9 | **9** | 13 | SKIP LOCKED + leases; reference-entity contention |
| Testing & quality-gate integrity | 8 | **10** | 15 | ops-console gate honest; **no Testcontainers / CI Postgres** |
| Security & auth | 8 | **8** | 10 | Jail + PKCE + roles; accepted no-audience |
| Operability & observability | 6 | **12** | 12 | Latency + availability SLIs, outbox_wait, `mutated_by`; traces deferred |
| Design judgment & docs | 11 | **12** | 12 | Mesh + fan-out designs + screenplay; assumptions Observability Q1 closed |
| **Total** | **82** | **93** | **100** | Demo yes · production no |

---

## Open P1 (2)

| ID | Finding | Evidence |
|----|---------|----------|
| **P1-1** | Shared advisor/security insert is still read-then-insert (no `ON CONFLICT`) — concurrent ETL can burn attempts → `TRANSIENT_EXHAUSTED` on valid feeds | `PortfolioLoadService.upsertAdvisor` / `resolveSecurity`; `security_current_cusip_ticker_uq` |
| **P1-2** | CI never executes Postgres — repositories mock `JdbcTemplate`; schema / view / triggers / `SKIP LOCKED` ungated | No Testcontainers; module workflows = unit gates only |

**Closed since last review**

| Was | Now |
|-----|-----|
| Stager `FAILED` with no ops retry | **Closed** — `STAGING_FAILED` + `POST /api/dlq/:id/retry-staging` |
| ops-console excluded hottest UI/server files | **Closed** — coverage includes DLQ/resubmit/staging retry paths |
| No operator attribution on DLQ mutations | **Closed** — `ops.feed_dlq.mutated_by` on repair/resubmit/requeue/retry-staging |
| No ETL `outbox_wait` stage timer | **Closed** — `farther.etl.outbox_wait` + Grafana stage strip |

P1-1 remains outside the accepted “no per-client advisory lock” risk — advisors/securities are shared across clients by construction.

---

## Open P2 (selected)

| Finding | Why |
|---------|-----|
| No distributed traces / log search | Observability Mesh metrics tenant only |
| Metrics-only mesh (no traces / log backend) | OTel collector metrics pipeline only; Tempo/OpenSearch deferred |
| DLQ resubmit success = client+time heuristic | Concurrent unrelated load can flip PROCESSED; weak `event_id` lineage |
| Staging `IOException`s all burn the same attempt budget | Disk blip vs zip-slip not classified |
| Closed / flat accounts invisible in `v_client_holding` | Inner join on holdings; UI reads only the view |
| No `*.json` allowlist on zip entries | Stray files → `feed_file` / DLQ noise |
| Stager claims `LIMIT 1` @ ~2.5s vs ETL drain | Claim latency can dominate under backlog |

---

## Observability (current)

| Layer | What exists |
|-------|-------------|
| **SLIs** | Stage timers + `farther.pipeline.e2e` (latency; **success-only by design**) + `farther.pipeline.terminal` (availability) + `farther.etl.outbox_wait` |
| **MDC** | `event_id` (+ webhook/feed_file/client on stager/etl) |
| **Mesh** | OTel Collector scrape → Prometheus → Grafana + OpenSLO catalog seed |
| **Dashboard** | http://localhost:3000/d/farther-pipeline-slo — budget/burn, stage means (incl. outbox wait), terminal success ratio |
| **Gaps** | Shared-entity upsert races; mocked-SQL CI; no distributed traces / log search |

---

## Top strengths

- Load + `markProcessed` in one owner-guarded TX
- Four-layer idempotency (path, `event_id`, coords, payload SHA)
- Integrity before accept, again before stage
- Day-scoped account/holding versioning + PIT view
- Poison/transient/unknown taxonomy with attempt budgets + staging DLQ retry
- **Micrometer → mesh → seeded OpenSLO** for the 30s E2E objective
- Docs / golden eval IDs stay aligned; fan-out target architectures documented

## Accepted risks (verified, not open)

- No per-client ETL lock; SCD2 processing time
- CREATE-only DDL / volume wipe
- Zip expand + staging `readAllBytes` under ingest cap
- Issuer-only JWT; unknown JSON ignored
- No field-level PII crypto
- Full traces/logs mesh still deferred (metrics tenant is **in**)
- **E2E latency OpenSLO is success-only** — `farther.pipeline.e2e` records loaded / duplicate-payload skip only. Poison and exhausted paths must **not** enter the latency histogram (would pollute p99 / ≤30s ratio). Durable failures are tracked separately via `farther.pipeline.terminal` + availability OpenSLO.

---

## Path to 92+

| Change | Score | Effort (eng-days) | Status |
|--------|------:|------------------:|--------|
| `ON CONFLICT` / advisory lock for advisor + security upserts | +4 | 1–2 | Open |
| Testcontainers CI tier (schema, view, concurrent shared CUSIP) | +4 | 2–4 | Open |
| Failure-aware availability SLI (`farther.pipeline.terminal`) | +2 | 1–1.5 | **Done** — companion to intentional success-only latency E2E |
| `farther.etl.outbox_wait` + Grafana stage | +1 | 0.5–1 | **Done** — claim returns `feed_file.recorded_at`; stage strip includes outbox wait |
| Actor columns on DLQ mutations (`mutated_by`) | +1 | 1–2 | **Done** — schema + repair/resubmit/requeue/retry-staging + UI |

### Effort detail — last three items (implemented)

#### 1. Failure-aware availability SLI — **done**

Latency E2E OpenSLO is **intentionally success-only** (accepted risk): poison must not pollute the 30s histogram. Availability is a **separate** SLI:

| Work | ~ | Detail |
|------|--:|--------|
| Counter / ratio metric | 0.3d | e.g. `farther.pipeline.terminal` with `outcome=loaded\|duplicate\|poison\|transient_exhausted` on all terminal ETL paths (today E2E only fires on loaded/duplicate) |
| Unit tests | 0.2d | Poller tests assert metric on poison + success |
| OpenSLO + Grafana | 0.4d | Availability (or error-budget) objective beside latency; one panel on farther-pipeline-slo |
| Docs / seed | 0.2d | `seed-slos.sql`, observability README, assumptions if needed |

**Risk:** low. No schema change. Catalog seed + Prometheus rules need a compose bounce for slo-catalog.

#### 2. `farther.etl.outbox_wait` + Grafana — **done**

`ops.feed_file.recorded_at` already exists (set at stager insert). Claim query already joins webhook `recorded_at`; extend to return **feed_file.recorded_at** and record `Duration` claimStart − row.recordedAt.

| Work | ~ | Detail |
|------|--:|--------|
| Claim SELECT + row field + `EtlMetrics.recordOutboxWait` | 0.25d | Histogram; record once per successful claim (or per process start) |
| Tests | 0.15d | Poller / metrics unit test |
| Grafana panel + caption | 0.2d | Stage strip; note claim+process+outbox+portfolio ≈ e2e (with caveats) |
| Docs | 0.1d | observability README stage model |

**Risk:** low. No DDL. Composition will still not be exact (webhook vs recorded_at, batching, multi-replica) — document that.

#### 3. Actor columns on DLQ mutations — **done**

Auth already exposes `preferred_username` in ops-console; mutations don’t persist it. `ops.feed_dlq` is versioned — add `actor` (or `mutated_by`) on each new version row.

| Work | ~ | Detail |
|------|--:|--------|
| DDL + comments in `01_schema.sql` | 0.2d | Demo is CREATE-only / volume wipe — no live migration story required locally |
| Thread actor through repair / resubmit / requeue / retry-staging | 0.5–0.8d | Server handlers + `dlq.ts` version inserts |
| UI: show actor on DLQ list/detail | 0.3d | |
| Tests | 0.3–0.5d | Server + client assertions |

**Risk:** medium-low. Touches every DLQ write path; easy to miss one endpoint. No JWT change if username already on request context.

**Calendar sum (last three only):** implemented in this pass (~+4 → **93**). Remaining P1s are the larger items (`ON CONFLICT` + Testcontainers).

### Verdict

The prior review’s operability hole is filled: **latency + availability SLIs are real**, outbox wait is visible, and DLQ mutations carry an actor. The score cap is now **shared reference-entity races** and **mocked-SQL CI**. Fix P1-1 and P1-2 → ~95+ with honest remaining gaps (traces/logs deferred).

---

*Prior review (82/100) retained only as history in git. This file is the current scorecard.*
