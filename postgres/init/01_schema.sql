-- farther database: portfolio write model + ops control plane.
--
-- Single source of truth: CREATE-only DDL. No ALTER migrations.
-- Safe to re-run: drops schemas portfolio and ops, then recreates both.
--
-- Schemas:
--   portfolio — versioned client book (advisor/client/security SCD2; account/holding day-scoped)
--   ops       — webhook receipts, feed_file outbox, feed_dlq
--
-- Referential integrity (portfolio): no declarative FKs. Deferred CONSTRAINT TRIGGERs.

DROP SCHEMA IF EXISTS portfolio CASCADE;
DROP SCHEMA IF EXISTS ops CASCADE;

CREATE SCHEMA portfolio;

COMMENT ON SCHEMA portfolio IS
  'Client portfolio write model. Advisor/client/security use in/out SCD2; account/holding use as_of_date + version_number. CQRS read: v_client_holding.';

-- Far-future sentinel for open SCD2 versions (advisor/client/security only).
-- CONSTANT: CURRENT_OUT = '9999-12-31 23:59:59+00'

CREATE SEQUENCE portfolio.security_id_seq AS BIGINT;

-- ---------------------------------------------------------------------------
-- advisor
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.advisor (
    id               BIGSERIAL PRIMARY KEY,
    advisor_id       TEXT        NOT NULL,
    version_number   INTEGER     NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT advisor_version_positive CHECK (version_number >= 1),
    CONSTRAINT advisor_in_before_out CHECK ("in" < "out"),
    CONSTRAINT advisor_business_version_uq UNIQUE (advisor_id, version_number),
    CONSTRAINT advisor_business_out_uq UNIQUE (advisor_id, "out")
);

CREATE INDEX advisor_out_idx ON portfolio.advisor ("out");

COMMENT ON TABLE portfolio.advisor IS
  'Versioned advisor. Feed field: advisor_id.';
COMMENT ON COLUMN portfolio.advisor.event_timestamp IS
  'Feed last_updated (or ingest clock when the feed has no per-entity timestamp), stored as event_timestamp.';
COMMENT ON COLUMN portfolio.advisor."in" IS 'Version validity start (inclusive).';
COMMENT ON COLUMN portfolio.advisor."out" IS
  'Version validity end. Current row uses 9999-12-31 23:59:59+00. Only column updated on close.';

-- ---------------------------------------------------------------------------
-- client
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.client (
    id               BIGSERIAL PRIMARY KEY,
    client_id        TEXT        NOT NULL,
    version_number   INTEGER     NOT NULL,
    first_name       TEXT        NOT NULL,
    last_name        TEXT        NOT NULL,
    email            TEXT        NOT NULL,
    advisor_id       TEXT        NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT client_version_positive CHECK (version_number >= 1),
    CONSTRAINT client_in_before_out CHECK ("in" < "out"),
    CONSTRAINT client_business_version_uq UNIQUE (client_id, version_number),
    CONSTRAINT client_business_out_uq UNIQUE (client_id, "out")
);

CREATE INDEX client_out_idx ON portfolio.client ("out");
CREATE INDEX client_advisor_id_idx ON portfolio.client (advisor_id);

COMMENT ON TABLE portfolio.client IS
  'Versioned client. Feed vocabulary uses client_id. Every client requires a current advisor '
  '(asymmetric: advisors may have zero current clients after reassignment).';
COMMENT ON COLUMN portfolio.client.advisor_id IS
  'Required business key of the assigned advisor. Feed must supply non-blank advisor_id '
  '(ETL MISSING_FIELD DLQ otherwise). Deferred trigger client_requires_current_advisor '
  'enforces a live portfolio.advisor row at COMMIT.';
COMMENT ON COLUMN portfolio.client.event_timestamp IS
  'Feed last_updated stored as event_timestamp to avoid naming confusion.';

-- ---------------------------------------------------------------------------
-- account (as_of_date = UTC date of feed last_updated; cash is a holding)
-- Day-scoped versions: no "out". Latest version_number wins for that day.
-- ---------------------------------------------------------------------------

CREATE TYPE portfolio.account_status AS ENUM (
    'ACTIVE',
    'PENDING',
    'UPDATING',
    'INACTIVE',
    'SUSPENDED',
    'CLOSED'
);

COMMENT ON TYPE portfolio.account_status IS
  'Operational/verification status. Soft holds (PENDING/UPDATING/INACTIVE/SUSPENDED) keep holdings; CLOSED expects an empty book.';

CREATE TABLE portfolio.account (
    id               BIGSERIAL PRIMARY KEY,
    account_id       TEXT           NOT NULL,
    client_id        TEXT           NOT NULL,
    version_number   INTEGER        NOT NULL,
    account_type     TEXT           NOT NULL,
    custodian        TEXT           NOT NULL,
    opened_date      DATE           NOT NULL,
    status           portfolio.account_status NOT NULL,
    as_of_date       DATE           NOT NULL,
    event_timestamp  TIMESTAMPTZ    NOT NULL,
    "in"             TIMESTAMPTZ    NOT NULL,
    CONSTRAINT account_version_positive CHECK (version_number >= 1)
);

-- DESC on version_number so "latest for day" is an index-ordered walk.
CREATE UNIQUE INDEX account_day_version_uq
    ON portfolio.account (account_id, as_of_date, version_number DESC);

CREATE INDEX account_client_id_idx ON portfolio.account (client_id);
CREATE INDEX account_as_of_date_idx ON portfolio.account (as_of_date);
CREATE INDEX account_current_book_idx
    ON portfolio.account (account_id, as_of_date DESC, version_number DESC);

COMMENT ON TABLE portfolio.account IS
  'Day-scoped account versions (no out). Same as_of_date may have many versions (corrections); '
  'latest version_number wins. Currency assumed USD. Cash is a holding (asset_class=CASH); '
  'account total is computed in v_client_holding as sum(holding.market_value). '
  'ETL validates feed total_value ≈ sum(holdings.market_value) (±0.02) but does not store total_value.';
COMMENT ON COLUMN portfolio.account.as_of_date IS
  'Business/as-of calendar date for this snapshot: UTC date portion of feed last_updated (same instant as event_timestamp).';
COMMENT ON COLUMN portfolio.account."in" IS
  'When this version was written (wall clock). Multiple ins may exist for one as_of_date.';
COMMENT ON COLUMN portfolio.account.version_number IS
  'Monotonic per (account_id, as_of_date); corrections bump the number.';
COMMENT ON COLUMN portfolio.account.status IS
  'Canonical status (ACTIVE/PENDING/UPDATING/INACTIVE/SUSPENDED/CLOSED). ETL normalizes feed aliases before insert.';
COMMENT ON COLUMN portfolio.account.account_type IS 'Feed account_type, e.g. INDIVIDUAL, ROTH_IRA.';

-- ---------------------------------------------------------------------------
-- security (security_id from portfolio.security_id_seq for new securities)
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.security (
    id               BIGSERIAL PRIMARY KEY,
    security_id      BIGINT      NOT NULL,
    version_number   INTEGER     NOT NULL,
    ticker           TEXT        NOT NULL,
    cusip            TEXT        NOT NULL,
    description      TEXT        NOT NULL,
    asset_class      TEXT        NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT security_version_positive CHECK (version_number >= 1),
    CONSTRAINT security_in_before_out CHECK ("in" < "out"),
    CONSTRAINT security_business_version_uq UNIQUE (security_id, version_number),
    CONSTRAINT security_business_out_uq UNIQUE (security_id, "out")
);

CREATE UNIQUE INDEX security_current_cusip_ticker_uq
    ON portfolio.security (cusip, ticker)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX security_out_idx ON portfolio.security ("out");
CREATE INDEX security_ticker_idx ON portfolio.security (ticker);
CREATE INDEX security_cusip_idx ON portfolio.security (cusip);

COMMENT ON TABLE portfolio.security IS
  'Versioned security master. Identity is (cusip, ticker) among current rows; neither changes via portfolio feed in this demo.';
COMMENT ON COLUMN portfolio.security.security_id IS
  'Stable generated id (nextval portfolio.security_id_seq for new securities); reused across versions of the same (cusip, ticker).';
COMMENT ON COLUMN portfolio.security.asset_class IS
  'Feed asset_class, e.g. US_EQUITY, FIXED_INCOME, INTL_EQUITY, CASH.';

-- ---------------------------------------------------------------------------
-- holding (day-scoped; no "out". Absent for a day = closed that day.)
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.holding (
    id                      BIGSERIAL PRIMARY KEY,
    account_id              TEXT           NOT NULL,
    security_id             BIGINT         NOT NULL,
    as_of_date              DATE           NOT NULL,
    account_version_number  INTEGER        NOT NULL,
    version_number          INTEGER        NOT NULL,
    quantity                NUMERIC(28, 8) NOT NULL,
    cost_basis              NUMERIC(20, 4) NOT NULL,
    market_value            NUMERIC(20, 4) NOT NULL,
    price                   NUMERIC(20, 8) NOT NULL,
    event_timestamp         TIMESTAMPTZ    NOT NULL,
    "in"                    TIMESTAMPTZ    NOT NULL,
    CONSTRAINT holding_version_positive CHECK (version_number >= 1),
    CONSTRAINT holding_account_version_positive CHECK (account_version_number >= 1)
);

CREATE UNIQUE INDEX holding_day_version_uq
    ON portfolio.holding (account_id, security_id, as_of_date, version_number DESC);

CREATE INDEX holding_account_id_idx ON portfolio.holding (account_id);
CREATE INDEX holding_security_id_idx ON portfolio.holding (security_id);
CREATE INDEX holding_as_of_date_idx ON portfolio.holding (as_of_date);
CREATE INDEX holding_account_day_version_idx
    ON portfolio.holding (account_id, as_of_date, account_version_number);

COMMENT ON TABLE portfolio.holding IS
  'Day-scoped account holding versions (no out). Same as_of_date may have corrections; '
  'latest version_number wins. Positions absent from a day snapshot simply have no row for that day. '
  'account_version_number ties the holding to a specific portfolio.account version for that day.';
COMMENT ON COLUMN portfolio.holding.as_of_date IS
  'Same business day as the account snapshot this holding belongs to.';
COMMENT ON COLUMN portfolio.holding.account_version_number IS
  'portfolio.account.version_number for the same (account_id, as_of_date). '
  'Used by v_client_holding instead of matching write timestamps ("in").';
COMMENT ON COLUMN portfolio.holding."in" IS
  'When this version was written (wall clock).';
COMMENT ON COLUMN portfolio.holding.market_value IS 'Feed market_value (USD); not recomputed from quantity * price on write.';
COMMENT ON COLUMN portfolio.holding.price IS 'Feed price (USD).';

-- ---------------------------------------------------------------------------
-- Deferred referential integrity
-- ---------------------------------------------------------------------------

CREATE FUNCTION portfolio.require_current_advisor()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.advisor a
        WHERE a.advisor_id = NEW.advisor_id
          AND a."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current advisor for advisor_id=%', NEW.advisor_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION portfolio.require_current_client()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.client c
        WHERE c.client_id = NEW.client_id
          AND c."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current client for client_id=%', NEW.client_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

-- Holding must reference the specific account version for the same as_of_date.
CREATE FUNCTION portfolio.require_account_for_holding_day()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.account a
        WHERE a.account_id = NEW.account_id
          AND a.as_of_date = NEW.as_of_date
          AND a.version_number = NEW.account_version_number
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no account for account_id=% as_of_date=% version_number=%',
            NEW.account_id, NEW.as_of_date, NEW.account_version_number
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION portfolio.require_current_security()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.security s
        WHERE s.security_id = NEW.security_id
          AND s."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current security for security_id=%', NEW.security_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER client_requires_current_advisor
    AFTER INSERT OR UPDATE OF advisor_id ON portfolio.client
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_advisor();

CREATE CONSTRAINT TRIGGER account_requires_current_client
    AFTER INSERT OR UPDATE OF client_id ON portfolio.account
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_client();

CREATE CONSTRAINT TRIGGER holding_requires_account_for_day
    AFTER INSERT OR UPDATE OF account_id, as_of_date, account_version_number ON portfolio.holding
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_account_for_holding_day();

CREATE CONSTRAINT TRIGGER holding_requires_current_security
    AFTER INSERT OR UPDATE OF security_id ON portfolio.holding
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_security();

-- ---------------------------------------------------------------------------
-- CQRS read model: latest account/holding version for each as_of_date
-- ---------------------------------------------------------------------------
-- Filter in the app: WHERE client_id = ? AND as_of_date = ?.

CREATE VIEW portfolio.v_client_holding AS
WITH latest_account AS (
    SELECT DISTINCT ON (a.account_id, a.as_of_date)
        a.*
    FROM portfolio.account a
    ORDER BY a.account_id, a.as_of_date, a.version_number DESC
),
latest_holding AS (
    SELECT DISTINCT ON (h.account_id, h.security_id, h.as_of_date)
        h.*
    FROM portfolio.holding h
    ORDER BY h.account_id, h.security_id, h.as_of_date, h.version_number DESC
)
SELECT
    c.client_id,
    c.first_name,
    c.last_name,
    c.email,
    c.advisor_id,
    a.as_of_date,
    a.account_id,
    a.account_type,
    a.custodian,
    a.status AS account_status,
    COALESCE(
        SUM(h.market_value) FILTER (WHERE s.asset_class = 'CASH')
            OVER (PARTITION BY a.id),
        0
    ) AS cash_balance,
    SUM(h.market_value) OVER (PARTITION BY a.id) AS account_total_value,
    a.version_number AS account_version,
    h.security_id,
    h.quantity,
    h.price,
    h.market_value,
    h.cost_basis,
    h.version_number AS holding_version,
    h.event_timestamp,
    s.ticker,
    s.cusip,
    s.description AS security_description,
    s.asset_class
FROM latest_account a
JOIN portfolio.client c
  ON c.client_id = a.client_id
 AND c."in" <= a."in"
 AND c."out" > a."in"
JOIN latest_holding h
  ON h.account_id = a.account_id
 AND h.as_of_date = a.as_of_date
 AND h.account_version_number = a.version_number
JOIN portfolio.security s
  ON s.security_id = h.security_id
 AND s."in" <= a."in"
 AND s."out" > a."in";

COMMENT ON VIEW portfolio.v_client_holding IS
  'CQRS read model: latest account version per as_of_date, with holdings written in the same load '
  '(matching account.in). Same-day corrections replace the book; prior same-day holding versions '
  'are ignored. Client/security are point-in-time at account.in. Filter by client_id and as_of_date.';

-- ===========================================================================
-- Ops control plane
-- ===========================================================================

CREATE SCHEMA ops;

COMMENT ON SCHEMA ops IS
  'Operational ingest state (webhooks, feed_file outbox, DLQ). Same database as portfolio; separate schema.';

CREATE TYPE ops.webhook_event_status AS ENUM (
    'ACCEPTED',
    'PROCESSING',
    'PROCESSED',
    'FAILED'
);

CREATE TABLE ops.webhook_event (
    id                  BIGSERIAL PRIMARY KEY,
    event_id            TEXT        NOT NULL,
    event_type          TEXT        NOT NULL,
    occurred_at         TIMESTAMPTZ NOT NULL,
    source              TEXT        NOT NULL,
    absolute_path       TEXT        NOT NULL,
    checksum            TEXT        NOT NULL,
    checksum_algorithm  TEXT        NOT NULL,
    payload             JSONB       NOT NULL,
    status              ops.webhook_event_status NOT NULL,
    owner               TEXT,
    claimed_at          TIMESTAMPTZ,
    processed_at        TIMESTAMPTZ,
    attempt_count       INT         NOT NULL DEFAULT 0,
    last_error          TEXT,
    failed_at           TIMESTAMPTZ,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT webhook_event_event_id_uq UNIQUE (event_id),
    CONSTRAINT webhook_event_absolute_path_uq UNIQUE (absolute_path)
);

CREATE INDEX webhook_event_recorded_at_idx ON ops.webhook_event (recorded_at DESC);
CREATE INDEX webhook_event_status_idx ON ops.webhook_event (status);
CREATE INDEX webhook_event_accepted_recorded_at_idx
    ON ops.webhook_event (recorded_at ASC)
    WHERE status = 'ACCEPTED';
CREATE INDEX webhook_event_processed_at_idx ON ops.webhook_event (processed_at DESC);
CREATE INDEX webhook_event_failed_at_idx
    ON ops.webhook_event (failed_at DESC)
    WHERE status = 'FAILED';
CREATE INDEX webhook_event_processing_claimed_at_idx
    ON ops.webhook_event (claimed_at ASC)
    WHERE status = 'PROCESSING';

COMMENT ON TABLE ops.webhook_event IS
  'Webhook receipts persisted only after checksum verification succeeds, before 202 is returned.';
COMMENT ON COLUMN ops.webhook_event.payload IS
  'Full webhook JSON payload as received (snake_case).';
COMMENT ON COLUMN ops.webhook_event.status IS
  'Lifecycle: ACCEPTED → PROCESSING → PROCESSED, or FAILED after max unzip attempts '
  '(paired with ops.feed_dlq STAGING_FAILED; ops may reset to ACCEPTED).';
COMMENT ON COLUMN ops.webhook_event.owner IS
  'Stager/scheduler instance id that claimed the row for PROCESSING.';
COMMENT ON COLUMN ops.webhook_event.claimed_at IS
  'When the stager claimed this row (status moved to PROCESSING). Sweeper returns rows to ACCEPTED when claimed_at is older than the claim lease.';
COMMENT ON COLUMN ops.webhook_event.processed_at IS
  'When the stager finished unzip + feed_file inserts (status moved to PROCESSED).';
COMMENT ON COLUMN ops.webhook_event.attempt_count IS
  'Count of unzip/validation failures for this webhook_event. DB/transient failures do not increment.';
COMMENT ON COLUMN ops.webhook_event.last_error IS
  'Most recent staging error message (unzip, release-after-DB-failure, or stale-claim reclaim).';
COMMENT ON COLUMN ops.webhook_event.failed_at IS
  'When status moved to FAILED (terminal).';
COMMENT ON COLUMN ops.webhook_event.recorded_at IS
  'When ingest-api persisted this row (after checksum match).';

-- Coordinates of files staged from an accepted zip (stager outbox → ETL claim/load).
CREATE TABLE ops.feed_file (
    id                BIGSERIAL PRIMARY KEY,
    webhook_event_id  BIGINT      NOT NULL,
    event_id          TEXT        NOT NULL,
    zip_file_name     TEXT        NOT NULL,
    file_name         TEXT        NOT NULL,
    client_id         TEXT        NOT NULL,
    absolute_path     TEXT        NOT NULL,
    recorded_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- NULL until ETL finishes load or durable DLQ (claimed outbox; safe under concurrent BIGSERIAL).
    processed_at      TIMESTAMPTZ,
    -- Soft claim so portfolio load happens outside the claim TX (no lock held across I/O).
    process_owner       TEXT,
    process_claimed_at  TIMESTAMPTZ,
    -- Transient load failures across polls; exhausted → TRANSIENT_EXHAUSTED DLQ + processed_at.
    attempt_count     INT         NOT NULL DEFAULT 0,
    last_error        TEXT,
    -- Set when processed_at is set: loaded | duplicate_payload | poison | transient_exhausted | unknown
    terminal_outcome  TEXT,
    -- SHA-256 of staged JSON when known (loaded / duplicate_payload); NULL for early poison.
    payload_checksum  TEXT,
    CONSTRAINT feed_file_zip_and_name_uq UNIQUE (zip_file_name, file_name),
    CONSTRAINT feed_file_absolute_path_uq UNIQUE (absolute_path),
    CONSTRAINT feed_file_attempt_count_nonneg CHECK (attempt_count >= 0)
);

CREATE INDEX feed_file_event_id_idx ON ops.feed_file (event_id);
CREATE INDEX feed_file_client_id_idx ON ops.feed_file (client_id);
CREATE INDEX feed_file_webhook_event_id_idx ON ops.feed_file (webhook_event_id);
CREATE INDEX feed_file_unprocessed_idx ON ops.feed_file (id) WHERE processed_at IS NULL;
CREATE INDEX feed_file_duplicate_payload_idx
    ON ops.feed_file (processed_at DESC)
    WHERE terminal_outcome = 'duplicate_payload';

COMMENT ON TABLE ops.feed_file IS
  'One row per unzipped feed file. Distinct on (zip_file_name, file_name) for idempotent retries. '
  'Staging inserts unprocessed rows; ETL claims, loads portfolio (or DLQs), then sets processed_at.';
COMMENT ON COLUMN ops.feed_file.zip_file_name IS
  'Zip file name only (e.g. client-portfolio-….zip), not the full landing path.';
COMMENT ON COLUMN ops.feed_file.file_name IS
  'Entry name inside the zip / relative path under the extract directory (unchanged).';
COMMENT ON COLUMN ops.feed_file.client_id IS
  'Derived from the entry base name without extension (e.g. CLT-10001.json → CLT-10001).';
COMMENT ON COLUMN ops.feed_file.absolute_path IS
  'Absolute path under /farther-feed/staging/{zip_file_name}/…';
COMMENT ON COLUMN ops.feed_file.processed_at IS
  'When ETL finished this row (portfolio load or durable DLQ); NULL means still in the outbox.';
COMMENT ON COLUMN ops.feed_file.process_owner IS
  'ETL instance that claimed this row for load (cleared after process or lease release).';
COMMENT ON COLUMN ops.feed_file.process_claimed_at IS
  'When process_owner claimed the row; stale claims are reclaimable after the outbox lease.';
COMMENT ON COLUMN ops.feed_file.attempt_count IS
  'Transient ETL failures across polls. On exhaustion ETL durable-DLQs (TRANSIENT_EXHAUSTED) and '
  'sets processed_at. Ops may requeue by clearing processed_at and resetting attempt_count.';
COMMENT ON COLUMN ops.feed_file.last_error IS
  'Most recent transient failure message (cleared on successful load or ops requeue).';
COMMENT ON COLUMN ops.feed_file.terminal_outcome IS
  'Why processed_at was set: loaded, duplicate_payload (checksum already applied — no portfolio rewrite), '
  'poison, transient_exhausted, or unknown. Cleared on ops requeue.';
COMMENT ON COLUMN ops.feed_file.payload_checksum IS
  'SHA-256 hex of staged client JSON when known. Set for loaded and duplicate_payload; aids ops '
  'correlation with ops.feed_payload_applied.';

-- Content-addressed ETL idempotency: identical client JSON bytes apply at most once.
CREATE TABLE ops.feed_payload_applied (
    checksum           TEXT        NOT NULL,
    checksum_algorithm TEXT        NOT NULL,
    feed_file_id       BIGINT,
    client_id          TEXT,
    file_name          TEXT,
    absolute_path      TEXT,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT feed_payload_applied_checksum_pk PRIMARY KEY (checksum)
);

CREATE INDEX feed_payload_applied_client_id_idx ON ops.feed_payload_applied (client_id);
CREATE INDEX feed_payload_applied_feed_file_id_idx ON ops.feed_payload_applied (feed_file_id);

COMMENT ON TABLE ops.feed_payload_applied IS
  'SHA-256 of staged client JSON bytes. Inserted in the same TX as portfolio load; '
  'duplicate checksum means the payload was already applied — mark outbox processed, do not DLQ.';
COMMENT ON COLUMN ops.feed_payload_applied.checksum IS
  'Hex digest of the raw client JSON file (SHA-256).';
COMMENT ON COLUMN ops.feed_payload_applied.feed_file_id IS
  'ops.feed_file.id that first successfully applied this payload.';

-- Poison client JSON / load failures (ETL). Outbox row is marked processed only after a successful insert.
-- Versioned like portfolio entities: repair closes the live row and inserts the next version.
CREATE SEQUENCE IF NOT EXISTS ops.feed_dlq_dlq_id_seq;

CREATE TYPE ops.feed_dlq_status AS ENUM (
    'NEW',
    'REPAIRED',
    'RESUBMITTED',
    'PROCESSED',
    'ERRORED'
);

CREATE TABLE ops.feed_dlq (
    id                 BIGSERIAL PRIMARY KEY,
    dlq_id             BIGINT      NOT NULL DEFAULT nextval('ops.feed_dlq_dlq_id_seq'),
    version_number     INTEGER     NOT NULL,
    status             ops.feed_dlq_status NOT NULL DEFAULT 'NEW',
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    client_id          TEXT,
    event_id           TEXT,
    webhook_event_id   BIGINT,
    zip_file_name      TEXT,
    file_name          TEXT,
    absolute_path      TEXT,
    payload            TEXT,
    error_code         TEXT        NOT NULL,
    detail             TEXT        NOT NULL,
    attempt_count      INT         NOT NULL DEFAULT 1,
    resubmit_event_id  TEXT,
    related_dlq_id     BIGINT,
    mutated_by         TEXT,
    "in"               TIMESTAMPTZ NOT NULL,
    "out"              TIMESTAMPTZ NOT NULL,
    CONSTRAINT feed_dlq_version_positive CHECK (version_number >= 1),
    CONSTRAINT feed_dlq_in_before_out CHECK ("in" < "out"),
    CONSTRAINT feed_dlq_business_version_uq UNIQUE (dlq_id, version_number),
    CONSTRAINT feed_dlq_business_out_uq UNIQUE (dlq_id, "out")
);

CREATE INDEX feed_dlq_out_idx ON ops.feed_dlq ("out");
CREATE INDEX feed_dlq_recorded_at_idx ON ops.feed_dlq (recorded_at DESC);
CREATE INDEX feed_dlq_client_id_idx ON ops.feed_dlq (client_id);
CREATE INDEX feed_dlq_error_code_idx ON ops.feed_dlq (error_code);
CREATE INDEX feed_dlq_event_id_idx ON ops.feed_dlq (event_id);
CREATE INDEX feed_dlq_status_idx ON ops.feed_dlq (status);
CREATE INDEX feed_dlq_resubmit_event_id_idx ON ops.feed_dlq (resubmit_event_id)
    WHERE resubmit_event_id IS NOT NULL;
CREATE INDEX feed_dlq_live_recorded_idx ON ops.feed_dlq (recorded_at DESC)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

COMMENT ON TABLE ops.feed_dlq IS
  'Dead-letter for poison / exhausted ETL failures and stager STAGING_FAILED. '
  'Append-only versions per dlq_id; live row has out=9999-12-31.';
COMMENT ON COLUMN ops.feed_dlq.dlq_id IS
  'Stable business key across payload repair versions (allocated on first poison insert).';
COMMENT ON COLUMN ops.feed_dlq.version_number IS
  'Monotonic version per dlq_id; repair closes the live row and inserts version_number+1.';
COMMENT ON COLUMN ops.feed_dlq.status IS
  'Lifecycle: NEW → REPAIRED → RESUBMITTED → PROCESSED | ERRORED. Carried on each version row.';
COMMENT ON COLUMN ops.feed_dlq.payload IS
  'Client JSON text when readable; otherwise null (e.g. missing staging file). Ops may repair and version.';
COMMENT ON COLUMN ops.feed_dlq.error_code IS
  'Stable machine code: MALFORMED_JSON, MISSING_FIELD, TYPE_MISMATCH, TOTAL_VALUE, '
  'CLOSED_WITH_HOLDINGS, UNKNOWN_STATUS, TRANSIENT_EXHAUSTED, STAGING_FAILED, …';
COMMENT ON COLUMN ops.feed_dlq.detail IS
  'Human-readable failure description (exception message / validation detail).';
COMMENT ON COLUMN ops.feed_dlq.resubmit_event_id IS
  'Webhook event_id used when this case was resubmitted from ops-console.';
COMMENT ON COLUMN ops.feed_dlq.related_dlq_id IS
  'When status=ERRORED after resubmit, the new poison dlq_id that resulted.';
COMMENT ON COLUMN ops.feed_dlq.mutated_by IS
  'Ops actor (Keycloak preferred_username) for console mutations; NULL for system/ETL inserts.';
COMMENT ON COLUMN ops.feed_dlq."in" IS 'Version validity start (inclusive).';
COMMENT ON COLUMN ops.feed_dlq."out" IS 'Version validity end; live = 9999-12-31 23:59:59+00.';
