#!/usr/bin/env bash
# Apply ops DDL to farther_ops (not the portfolio database).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER}" --dbname farther_ops <<'EOSQL'
CREATE SCHEMA IF NOT EXISTS ops;

COMMENT ON SCHEMA ops IS
  'Operational ingest state (webhooks, job tracking). Separate database from portfolio user data.';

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
    status              TEXT        NOT NULL,
    recorded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT webhook_event_event_id_uq UNIQUE (event_id),
    CONSTRAINT webhook_event_absolute_path_uq UNIQUE (absolute_path),
    CONSTRAINT webhook_event_status_check CHECK (status IN ('accepted'))
);

CREATE INDEX webhook_event_recorded_at_idx ON ops.webhook_event (recorded_at DESC);
CREATE INDEX webhook_event_status_idx ON ops.webhook_event (status);

COMMENT ON TABLE ops.webhook_event IS
  'Webhook receipts persisted only after checksum verification succeeds, before 202 is returned.';
COMMENT ON COLUMN ops.webhook_event.payload IS
  'Full webhook JSON payload as received (snake_case).';
COMMENT ON COLUMN ops.webhook_event.status IS
  'Processing state at record time. Currently only accepted.';
COMMENT ON COLUMN ops.webhook_event.recorded_at IS
  'When ingest-api persisted this row (after checksum match).';
EOSQL
