# Farther demo screenplay — client portfolio feed pipeline

**Audience:** Farther (product / eng / ops)  
**Goal:** Show a credible E2E path from feed arrival → queryable holdings, with ops + SLO signal  
**Length:** ~6–7 minutes (trim to 5 by dropping Scene 5)  
**Recorder:** Kap — mic on; prefer 1080p / 16:9; crop to one browser window when possible  

---

## Prep (10–15 min before record)

1. `docker compose up -d` — wait until harness Dependency health is green.
2. Browser tabs ready (logged in as `admin` / `admin`):
   - Harness → http://localhost:8081  
   - Ops Console → http://localhost:8085  
   - Portfolio UI → http://localhost:8095  
   - Grafana SLO → http://localhost:3000/d/farther-pipeline-slo (`admin` / `admin` if prompted)
3. Warm the pipeline once (Generate feed N=3) so metrics/panels are not empty.
4. Note one `client_id` from a successful load (harness log / ops / portfolio) for Scene 4.
5. Close Slack / notifications; hide bookmarks bar if noisy.

**Talk track tone:** calm, concrete, no jargon dump. Name the problem → show the flow → prove ops + latency.

---

## Title card (optional, 5s)

**On screen:** Dark or blank slide / Notion title  

**VO:**  
“Hi — quick walkthrough of a client portfolio feed pipeline built for a wealth platform like Farther: secure ingest, staged unzip, outbox-driven ETL into a versioned book, with ops and an E2E latency SLO.”

---

## Scene 1 — Architecture in one breath (45–60s)

**On screen:** root README mermaid / [DESIGN_DECISIONS](DESIGN_DECISIONS.md) one-pager, or a simple slide:

`Zip → webhook ingest → stager ×2 → ops.feed_file outbox → etl ×4 → portfolio.* → Portfolio UI`

**VO:**  
“Custodian-style zip lands on disk. A JWT-secured webhook tells ingest the path and SHA-256. Stager claims the event, re-checks the checksum, unzips, and writes unprocessed outbox rows. ETL workers soft-claim those rows with `SKIP LOCKED`, load a versioned portfolio model, and mark the outbox done in the same transaction. Ops watches lag and DLQ; Portfolio UI reads as-of holdings.”

**Do not:** deep-dive SCD2 or Kafka history.

---

## Scene 2 — Happy path: generate + ingest (90–110s)

**On screen:** Harness → Dependency health (brief) → Generate feed  

**Actions:**
1. Scroll health cards — “Keycloak, ingest, stager, etl, ops, portfolio, SLO, Postgres.”
2. Generate feed: set **N = 5** (or 3 if you want speed).
3. Click **Generate zip & notify ingest-api**.
4. Point at result: zip path, checksum, webhook **202**.

**VO:**  
“Harness stands in for the upstream feed drop. It writes a zip under the landing volume and posts the webhook with the absolute path and checksum. Ingest jails the path under the landing root, verifies SHA-256, and records an accepted webhook event — idempotent on duplicate event id with the same path.”

**Pause 2s** on the 202 body so `event_id` is readable.

---

## Scene 3 — Ops: arrival → staging → outbox (60–75s)

**On screen:** Ops Console  

**Actions:**
1. Refresh / wait ~2–5s for auto-refresh.
2. Show arrival / staging progressing to processed.
3. Show outbox lag dropping as ETL drains.
4. Optional 10s: open DLQ page and say “poison feeds land here with repair, resubmit, or requeue — I won’t exercise that in this cut.”

**VO:**  
“Ops is the control plane. You can see webhook arrival, stager work, and outbox drain without tailing logs. Workers are multi-replica — two stagers, four ETLs — coordinating through Postgres locks, not a message bus.”

---

## Scene 4 — Portfolio UI: proof the book updated (60–75s)

**On screen:** Portfolio UI  

**Actions:**
1. Enter the warm `client_id` and today’s (or feed) as-of date.
2. Load holdings.
3. Point at account pane: cash, account total, qty (2-decimal fractional shares), market value.

**VO:**  
“Same data, CQRS-style read path — `v_client_holding` as of a date. Holdings are a full snapshot per account; quantities support fractional shares. This is what an advisor-facing surface would consume.”

---

## Scene 5 — Observability / SLO (45–60s) *[optional for 5‑min cut]*

**On screen:** Grafana farther-pipeline-slo dashboard  

**Actions:**
1. Stage latency strip: webhook / stager claim / process / portfolio / e2e.
2. Mention OpenSLO: **99% of files queryable within 30s** of webhook accept (30-day window in catalog).

**VO:**  
“Micrometer histograms from ingest, stager, and ETL feed Prometheus. The E2E timer is webhook recorded-at to portfolio available. We’re not guessing green — we’re measuring the path Farther would care about: time-to-book.”

---

## Scene 6 — Close (30–40s)

**On screen:** Back to architecture one-liner or harness health all green  

**VO:**  
“To recap: secure webhook ingest, checksum-verified staging, outbox ETL into a versioned portfolio store, ops for lag and DLQ, portfolio read UI, and an E2E latency SLO. Happy to go deeper on versioning rules, duplicate payload skip, or failure modes next. Thanks.”

**End:** freeze 2s, stop Kap.

---

## Shot list (Kap checklist)

| # | Tab | Clip focus | ~Time |
|---|-----|------------|-------|
| 0 | Title / slide | Problem + promise | 0:05 |
| 1 | Diagram | Flow left→right | 0:50 |
| 2 | Harness | Health + generate N=5 | 1:40 |
| 3 | Ops Console | Arrival / outbox | 1:05 |
| 4 | Portfolio UI | Client holdings | 1:05 |
| 5 | Grafana | E2E / stages | 0:50 |
| 6 | Close | Recap | 0:35 |
| | | **Total** | **~6:10** |

---

## If something breaks mid-take

| Symptom | Recovery line + action |
|---------|------------------------|
| Webhook 4xx | “Checksum or path jail — regenerating.” Re-run Generate. |
| Ops stuck ACCEPTED | “Stager claim lag — waiting on replica.” Wait 10s or glance stager health. |
| Portfolio empty | Wrong client/as-of — use client from generate payload / ops feed_file. |
| Grafana empty | “Fresh stack — metrics appear after first successful E2E.” Skip Scene 5. |

Do **not** debug live for more than 15s — cut, fix, re-record that scene.

---

## Suggested email blurb (with the video)

> Subject: Demo — client portfolio feed pipeline (ingest → book)  
>  
> Sharing a ~6 min walkthrough of a local stack that models Farther-style feed handling: Keycloak-secured webhook ingest, staged unzip, Postgres outbox ETL into a versioned portfolio model, ops console (lag/DLQ), portfolio as-of UI, and an OpenSLO E2E latency objective (99% &lt; 30s).  
> Happy to dig into any stage or failure mode.

---

## Recording tips

- One continuous take is fine; if you edit, cut on scene boundaries above.
- Speak slightly slower than normal; leave 1s after clicks before talking.
- Avoid scrolling while speaking — pause scroll, then talk.
- Do not show `.env`, tokens, or raw JWT strings; webhook 202 body is fine.
