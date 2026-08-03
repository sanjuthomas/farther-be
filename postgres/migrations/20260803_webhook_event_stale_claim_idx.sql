-- Stale PROCESSING reclaim (stager sweeper): look up by claimed_at.
CREATE INDEX IF NOT EXISTS webhook_event_processing_claimed_at_idx
    ON ops.webhook_event (claimed_at ASC)
    WHERE status = 'PROCESSING'::ops.webhook_event_status;

COMMENT ON COLUMN ops.webhook_event.claimed_at IS
  'When this row entered PROCESSING for the current owner. Stager sweeper returns rows to ACCEPTED when claimed_at is older than the claim lease.';
