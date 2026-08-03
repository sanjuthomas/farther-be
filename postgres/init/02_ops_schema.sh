#!/usr/bin/env bash
# Apply ops DDL to farther_ops (not the portfolio database).
# Single source of truth: CREATE-only DDL. No ALTER migrations.
# Safe to re-run: drops schema ops then recreates.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname farther_ops <<'EOSQL'
DROP SCHEMA IF EXISTS ops CASCADE;

CREATE SCHEMA ops;

COMMENT ON SCHEMA ops IS
  'Operational ingest state (webhooks, job tracking). Separate database from portfolio user data.';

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
  'Lifecycle: ACCEPTED → PROCESSING → PROCESSED, or FAILED (terminal unzip failure after max attempts).';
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

-- Coordinates of files staged from an accepted zip (stager outbox → Kafka → etl).
CREATE TABLE ops.feed_file (
    id                BIGSERIAL PRIMARY KEY,
    webhook_event_id  BIGINT      NOT NULL,
    event_id          TEXT        NOT NULL,
    zip_file_name     TEXT        NOT NULL,
    file_name         TEXT        NOT NULL,
    client_id         TEXT        NOT NULL,
    absolute_path     TEXT        NOT NULL,
    recorded_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- NULL until stager produces to Kafka (claimed outbox; safe under concurrent BIGSERIAL).
    published_at      TIMESTAMPTZ,
    CONSTRAINT feed_file_zip_and_name_uq UNIQUE (zip_file_name, file_name),
    CONSTRAINT feed_file_absolute_path_uq UNIQUE (absolute_path)
);

CREATE INDEX feed_file_event_id_idx ON ops.feed_file (event_id);
CREATE INDEX feed_file_client_id_idx ON ops.feed_file (client_id);
CREATE INDEX feed_file_webhook_event_id_idx ON ops.feed_file (webhook_event_id);
CREATE INDEX feed_file_unpublished_idx ON ops.feed_file (id) WHERE published_at IS NULL;

COMMENT ON TABLE ops.feed_file IS
  'One row per unzipped feed file. Distinct on (zip_file_name, file_name) for idempotent retries. '
  'Stager publishes unpublished rows to Kafka (SKIP LOCKED outbox); published_at set after produce.';
COMMENT ON COLUMN ops.feed_file.zip_file_name IS
  'Zip file name only (e.g. client-portfolio-….zip), not the full landing path.';
COMMENT ON COLUMN ops.feed_file.file_name IS
  'Entry name inside the zip / relative path under the extract directory (unchanged).';
COMMENT ON COLUMN ops.feed_file.client_id IS
  'Derived from the entry base name without extension (e.g. CLT-10001.json → CLT-10001).';
COMMENT ON COLUMN ops.feed_file.absolute_path IS
  'Absolute path under /farther-feed/staging/{zip_file_name}/…';
COMMENT ON COLUMN ops.feed_file.published_at IS
  'When stager produced this row to Kafka; NULL means still in the unpublished outbox.';

-- Poison client JSON / load failures (ETL). Offset is committed only after a successful insert.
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
    kafka_topic        TEXT,
    kafka_partition    INT,
    kafka_offset       BIGINT,
    attempt_count      INT         NOT NULL DEFAULT 1,
    resubmit_event_id  TEXT,
    related_dlq_id     BIGINT,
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
  'Dead-letter for poison or exhausted unknown ETL failures. Append-only versions per dlq_id; live row has out=9999-12-31.';
COMMENT ON COLUMN ops.feed_dlq.dlq_id IS
  'Stable business key across payload repair versions (allocated on first poison insert).';
COMMENT ON COLUMN ops.feed_dlq.version_number IS
  'Monotonic version per dlq_id; repair closes the live row and inserts version_number+1.';
COMMENT ON COLUMN ops.feed_dlq.status IS
  'Lifecycle: NEW → REPAIRED → RESUBMITTED → PROCESSED | ERRORED. Carried on each version row.';
COMMENT ON COLUMN ops.feed_dlq.payload IS
  'Client JSON text when readable; otherwise null (e.g. missing staging file). Ops may repair and version.';
COMMENT ON COLUMN ops.feed_dlq.error_code IS
  'Stable machine code: MALFORMED_JSON, MISSING_FIELD, TYPE_MISMATCH, TOTAL_VALUE, CLOSED_WITH_HOLDINGS, UNKNOWN_STATUS, …';
COMMENT ON COLUMN ops.feed_dlq.detail IS
  'Human-readable failure description (exception message / validation detail).';
COMMENT ON COLUMN ops.feed_dlq.resubmit_event_id IS
  'Webhook event_id used when this case was resubmitted from ops-console.';
COMMENT ON COLUMN ops.feed_dlq.related_dlq_id IS
  'When status=ERRORED after resubmit, the new poison dlq_id that resulted.';
COMMENT ON COLUMN ops.feed_dlq."in" IS 'Version validity start (inclusive).';
COMMENT ON COLUMN ops.feed_dlq."out" IS 'Version validity end; live = 9999-12-31 23:59:59+00.';
EOSQL
