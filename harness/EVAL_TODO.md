# Harness eval TODO — data integrity

Golden evals to add (or pin) for portfolio write-model integrity.  
Existing coverage lives in `app/evals/cases.py` and is listed in [AGENTS.md](../AGENTS.md).

Status: `[ ]` not started · `[~]` partial / documented gap · `[x]` done

---

## Done (baseline)

- [x] `pipeline_e2e` / `multi_client_pipeline` — happy-path load
- [x] `entity_version_bump` — reload bumps versions + closes prior
- [x] `holding_snapshot` — update, add, partial sell, full sell, re-add
- [x] `holding_alternating` — AB → A → B → AB (swap + dual re-open)
- [x] `client_profile_change` — last name + email change on same `client_id`

---

## High priority (money / book correctness)

- [ ] `total_value_rejected` — feed where `total_value ≠ cash + Σ holdings` (outside ±0.02); ETL fails; **no** new current account/holding versions for that load (atomic)
- [ ] `account_balances_update` — same account, new `cash_balance` / `total_value` / `as_of_date`; current account row matches; prior version closed
- [ ] `security_cusip_identity` — same CUSIP, changed ticker/description; one stable `security_id`, new security version; holdings still reference it
- [ ] `holding_cross_account_isolation` — ACC-1 and ACC-2 both hold CUSIP X; sell from ACC-1 only; ACC-2 holding stays current

---

## Medium (relationship / lifecycle)

- [ ] `client_advisor_change` — same `client_id`, new `advisor_id`; current client points at new advisor; both advisors have a current row (deferred RI)
- [ ] `multi_account_partial_feed` — day1 ACC-1+ACC-2; day2 only ACC-1 in feed. **Pin today’s behavior:** absent account is **not** closed (known product gap; see AGENTS out-of-scope). Prevents silent “fixes” later
- [ ] `account_status_and_empty_holdings` — e.g. ACTIVE → CLOSED (or equivalent) with empty holdings; current account status updated; no current holdings on that account

---

## Negative / poison (pipeline integrity)

- [ ] `malformed_json_no_partial_write` — incomplete/invalid client JSON; stager or ETL fails; no half-written current portfolio rows for that client
- [ ] `duplicate_holding_cusip_in_account` — two holdings with the same CUSIP in one account; pin reject vs last-wins (whichever we choose) so ETL behavior is stable
- [ ] `at_most_one_current_row` — after a multi-step reload, for client/account/holding business keys: `COUNT(*) … WHERE out = CURRENT_OUT` = 1

---

## Lower / later (policy or harness hardness)

- [ ] Close **accounts** absent from a client feed — blocked until product policy exists
- [ ] Out-of-order / late `last_updated` — no event-time ordering yet
- [ ] Concurrent double-load of same client — prefer unit-level `ConcurrentVersionException`; full harness race is optional

---

## Suggested next batch

1. `total_value_rejected`
2. `security_cusip_identity`
3. `holding_cross_account_isolation`
4. `client_advisor_change`
