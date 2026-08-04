# Harness eval TODO — data integrity

Golden evals to add (or pin) for portfolio write-model integrity.  
Existing coverage lives in `app/evals/cases.py` (`EvalCase.labels` for UI classification) and is listed in [AGENTS.md](../AGENTS.md).

Status: `[ ]` not started · `[~]` partial / documented gap · `[x]` done

---

## Done (baseline)

- [x] `pipeline_e2e` / `multi_client_pipeline` — happy-path load
- [x] `entity_version_bump` — reload bumps account+holding versions; unchanged advisor/client/security stay v1
- [x] `duplicate_payload_checksum_skip` — identical client JSON SHA-256 twice; second outbox `terminal_outcome=duplicate_payload`, no DLQ, no portfolio re-apply
- [x] `duplicate_event_id_idempotent` — re-POST same event_id + path → 202 accepted
- [x] `holding_snapshot` — update, add, partial sell, full sell, re-add
- [x] `holding_alternating` — AB → A → B → AB (swap + dual re-open)
- [x] `client_profile_change` — last name + email change on same `client_id`
- [x] `client_advisor_change` — same `client_id`, new `advisor_id`; both advisors stay current
- [x] `malformed_json_no_partial_write` — truncated JSON → `MALFORMED_JSON` DLQ; seeded rows unchanged
- [x] `view_snapshot_matches_feed` — feed A,B,C ↔ `v_client_holding` rows/qty
- [x] `view_no_cross_feed_security_blowup` — shared CUSIP history must not inflate target rows
- [x] `view_as_of_date_isolation` — day1 AB / day2 A stay isolated in the view
- [x] `view_three_day_holding_changes` — same client+accounts, 3 days, distinct holdings/qty asserted in the view
- [x] `view_multi_account_grouping` — two accounts, counts + cash per account
- [x] `view_after_sell_and_readd` — AB→A→B→AB reflected per `as_of_date`
- [x] `view_empty_holdings_day` — sell-all of securities → cash-only view rows that day; prior day intact
- [x] `account_status_lifecycle` — ACTIVE→PENDING→UPDATING→INACTIVE→SUSPENDED keep AB; CLOSED clears
- [x] `account_status_aliases` — Under Review / Account Updated / Restricted / … → canonical enum
- [x] `total_value_rejected` — bad total_value → `ops.feed_dlq` (`TOTAL_VALUE`); no current portfolio rows
- [x] `future_last_updated_dlq` — future `last_updated` → `ops.feed_dlq` (`FUTURE_LAST_UPDATED`); no portfolio write
- [x] `closed_with_holdings_dlq` — `CLOSED` + holdings → `ops.feed_dlq` (`CLOSED_WITH_HOLDINGS`); no portfolio write
- [x] `unknown_account_status_dlq` — unrecognized status → `ops.feed_dlq` (`UNKNOWN_STATUS`); no portfolio write
- [x] `account_opened_date_immutable_dlq` — changed `opened_date` → `ACCOUNT_IMMUTABLE`; seeded rows unchanged
- [x] `account_type_immutable_dlq` / `account_custodian_immutable_dlq` / `account_client_id_immutable_dlq`
- [x] `missing_field_dlq` — missing `total_value` → `MISSING_FIELD`
- [x] `type_mismatch_dlq` — non-numeric quantity → `TYPE_MISMATCH`
- [x] `type_mismatch_dlq_repair_resubmit` — TYPE_MISMATCH → ops-console repair → resubmit → portfolio + `PROCESSED`
- [x] `client_id_mismatch_dlq` — zip entry vs JSON `client_id` → `CLIENT_ID_MISMATCH`
- [x] `account_balances_update` — new cash/total/`as_of_date`; current day matches; prior-day row remains
- [x] `security_cusip_identity` — same CUSIP + new ticker → new `security_id`; old holding closes
- [x] `holding_cross_account_isolation` — sell CUSIP X from ACC-0 only; ACC-1 stays current
- [x] `partial_account_feed_dlq` — day1 ACC-0+ACC-1; day2 ACC-0 only → `PARTIAL_ACCOUNT_FEED`; seeded rows unchanged
- [x] `duplicate_holding_cusip_in_account` — duplicate CUSIP in one account → last-wins quantity (same-feed collapse)
- [x] `at_most_one_current_row` — after AB→A→AB, one current row per key; unchanged client stays v1

---

## DLQ / bad-data handling

ETL writes poison / exhausted-unknown failures to **`ops.feed_dlq`** (table-only). The outbox row is marked processed (`processed_at`) **only after** a successful DLQ insert (or successful load).

- [x] DDL `ops.feed_dlq` + ETL single datasource (`farther`: portfolio + ops schemas)
- [x] Poison → DLQ + mark processed (malformed JSON, missing fields, type mismatch, total_value, unknown status, CLOSED+holdings, …)
- [x] Transient (`ConcurrentVersionException` / DB) → release claim / retry, never silent skip
- [x] Unknown → configurable retries (`ETL_UNKNOWN_RETRY_MAX_ATTEMPTS`, default 3) then DLQ + mark processed
- [x] Across-poll transient budget → `TRANSIENT_EXHAUSTED` DLQ; ops **Requeue outbox**
- [x] `total_value_rejected` harness eval (covers former `total_value_rejected_dlq`)
- [x] `closed_with_holdings_dlq` harness eval
- [x] `unknown_account_status_dlq` harness eval
- [x] `malformed_json_no_partial_write` harness eval
- [x] `ACCOUNT_IMMUTABLE` harness evals (opened_date / account_type / custodian / client_id)
- [x] `MISSING_FIELD` / `TYPE_MISMATCH` / `CLIENT_ID_MISMATCH` harness evals
- [x] `type_mismatch_dlq_repair_resubmit` — poison → ops-console repair → resubmit → portfolio + `PROCESSED`
- [x] `partial_account_feed_dlq` — omit open account → `PARTIAL_ACCOUNT_FEED`
- [x] Ops-console DLQ page — repair → select REPAIRED → resubmit (zip+webhook) → monitor PROCESSED / ERRORED(related)
- [x] Ops-console **Requeue outbox** for `TRANSIENT_EXHAUSTED` (`POST /api/dlq/:dlqId/requeue`)
- [x] Stager terminal unzip → `STAGING_FAILED` DLQ — `poison_pill_zip` (zip-slip)
- [x] Stager terminal checksum → `STAGING_FAILED` DLQ — `staging_checksum_failed_dlq` (post-accept tamper)
- [x] Ops-console **Retry staging** for `STAGING_FAILED` (`POST /api/dlq/:dlqId/retry-staging`)

---

## Lower / later (policy or harness hardness)

- [x] Out-of-order / late `last_updated` — **accepted**: one ordered opening-balance feed per client per day; no client event-time guard (see assumptions.md)
- [x] Concurrent double-load of same client — **accepted**: one file per client; no per-`client_id` ETL lock (assumptions.md); unit-level unique/version conflicts remain

Open-account coverage is **all-or-nothing** (see AGENTS.md): omitting a current non-`CLOSED` account rejects the whole feed (`PARTIAL_ACCOUNT_FEED`). Pinned by `partial_account_feed_dlq`.

---

## Suggested next batch

1. Harness eval for ops requeue of `TRANSIENT_EXHAUSTED` (optional; unit-covered today)
2. Treat `STAGING_FILE_MISSING` as transient before terminal DLQ (P2)
3. ~~Compose golden-eval CI (integration + DLQ)~~ — **done** (`golden-evals.yml` + `app.evals.cli`)
