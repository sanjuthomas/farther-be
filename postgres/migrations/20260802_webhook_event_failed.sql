-- Terminal unzip failure status + attempt / error tracking for stager.
-- FAILED is permanent: vendor must send a new zip (new absolute_path / event).

ALTER TYPE ops.webhook_event_status ADD VALUE IF NOT EXISTS 'FAILED';

ALTER TABLE ops.webhook_event
    ADD COLUMN IF NOT EXISTS attempt_count INT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS last_error TEXT,
    ADD COLUMN IF NOT EXISTS failed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS webhook_event_failed_at_idx
    ON ops.webhook_event (failed_at DESC)
    WHERE status = 'FAILED'::ops.webhook_event_status;

COMMENT ON COLUMN ops.webhook_event.status IS
  'Lifecycle: ACCEPTED → PROCESSING → PROCESSED, or FAILED (terminal unzip failure after max attempts).';
COMMENT ON COLUMN ops.webhook_event.attempt_count IS
  'Count of unzip/validation failures for this webhook_event. DB/transient failures do not increment.';
COMMENT ON COLUMN ops.webhook_event.last_error IS
  'Most recent staging error message (unzip or release-after-DB-failure context).';
COMMENT ON COLUMN ops.webhook_event.failed_at IS
  'When status moved to FAILED (terminal).';
