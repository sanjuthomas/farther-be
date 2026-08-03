-- ETL poison / exhausted-unknown dead letters (table-only; no Kafka DLT).

CREATE TABLE IF NOT EXISTS ops.feed_dlq (
    id                 BIGSERIAL PRIMARY KEY,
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
    attempt_count      INT         NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS feed_dlq_recorded_at_idx ON ops.feed_dlq (recorded_at DESC);
CREATE INDEX IF NOT EXISTS feed_dlq_client_id_idx ON ops.feed_dlq (client_id);
CREATE INDEX IF NOT EXISTS feed_dlq_error_code_idx ON ops.feed_dlq (error_code);
CREATE INDEX IF NOT EXISTS feed_dlq_event_id_idx ON ops.feed_dlq (event_id);

COMMENT ON TABLE ops.feed_dlq IS
  'Dead-letter for poison or exhausted unknown ETL failures. One row per failed client file; portfolio write did not commit.';
COMMENT ON COLUMN ops.feed_dlq.payload IS
  'Client JSON text when readable; otherwise null (e.g. missing staging file).';
COMMENT ON COLUMN ops.feed_dlq.error_code IS
  'Stable machine code: MALFORMED_JSON, MISSING_FIELD, TYPE_MISMATCH, TOTAL_VALUE, CLOSED_WITH_HOLDINGS, UNKNOWN_STATUS, …';
COMMENT ON COLUMN ops.feed_dlq.detail IS
  'Human-readable failure description (exception message / validation detail).';
