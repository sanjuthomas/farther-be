-- Add processed_at for claim → PROCESSED duration (existing farther_ops DBs).
-- Fresh installs get this column from postgres/init/02_ops_schema.sh.

ALTER TABLE ops.webhook_event
    ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS webhook_event_processed_at_idx
    ON ops.webhook_event (processed_at DESC);

COMMENT ON COLUMN ops.webhook_event.processed_at IS
  'When the stager finished unzip + feed_file inserts (status moved to PROCESSED).';
