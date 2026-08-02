#!/usr/bin/env bash
# Apply ops DDL to farther_ops (not the portfolio database).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname farther_ops <<'EOSQL'
CREATE SCHEMA IF NOT EXISTS ops;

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

COMMENT ON TABLE ops.webhook_event IS
  'Webhook receipts persisted only after checksum verification succeeds, before 202 is returned.';
COMMENT ON COLUMN ops.webhook_event.payload IS
  'Full webhook JSON payload as received (snake_case).';
COMMENT ON COLUMN ops.webhook_event.status IS
  'Lifecycle: ACCEPTED → PROCESSING → PROCESSED, or FAILED (terminal unzip failure after max attempts).';
COMMENT ON COLUMN ops.webhook_event.owner IS
  'Stager/scheduler instance id that claimed the row for PROCESSING.';
COMMENT ON COLUMN ops.webhook_event.claimed_at IS
  'When the stager claimed this row (status moved to PROCESSING).';
COMMENT ON COLUMN ops.webhook_event.processed_at IS
  'When the stager finished unzip + feed_file inserts (status moved to PROCESSED).';
COMMENT ON COLUMN ops.webhook_event.attempt_count IS
  'Count of unzip/validation failures for this webhook_event. DB/transient failures do not increment.';
COMMENT ON COLUMN ops.webhook_event.last_error IS
  'Most recent staging error message (unzip or release-after-DB-failure context).';
COMMENT ON COLUMN ops.webhook_event.failed_at IS
  'When status moved to FAILED (terminal).';
COMMENT ON COLUMN ops.webhook_event.recorded_at IS
  'When ingest-api persisted this row (after checksum match).';

-- Coordinates of files staged from an accepted zip (Kafka JDBC source / etl).
CREATE TABLE ops.feed_file (
    id                BIGSERIAL PRIMARY KEY,
    webhook_event_id  BIGINT      NOT NULL,
    event_id          TEXT        NOT NULL,
    zip_file_name     TEXT        NOT NULL,
    file_name         TEXT        NOT NULL,
    client_id         TEXT        NOT NULL,
    absolute_path     TEXT        NOT NULL,
    recorded_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT feed_file_zip_and_name_uq UNIQUE (zip_file_name, file_name),
    CONSTRAINT feed_file_absolute_path_uq UNIQUE (absolute_path)
);

CREATE INDEX feed_file_event_id_idx ON ops.feed_file (event_id);
CREATE INDEX feed_file_client_id_idx ON ops.feed_file (client_id);
CREATE INDEX feed_file_webhook_event_id_idx ON ops.feed_file (webhook_event_id);

COMMENT ON TABLE ops.feed_file IS
  'One row per unzipped feed file. Distinct on (zip_file_name, file_name) for idempotent retries.';
COMMENT ON COLUMN ops.feed_file.zip_file_name IS
  'Zip file name only (e.g. client-portfolio-….zip), not the full landing path.';
COMMENT ON COLUMN ops.feed_file.file_name IS
  'Entry name inside the zip / relative path under the extract directory (unchanged).';
COMMENT ON COLUMN ops.feed_file.client_id IS
  'Derived from the entry base name without extension (e.g. CLT-10001.json → CLT-10001).';
COMMENT ON COLUMN ops.feed_file.absolute_path IS
  'Absolute path under /farther-feed/staging/{zip_file_name}/…';
EOSQL
