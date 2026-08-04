package com.farther.etl.dlq;

/** Stable machine codes for {@code ops.feed_dlq.error_code}. */
public enum FeedErrorCode {
    MALFORMED_JSON,
    MISSING_FIELD,
    TYPE_MISMATCH,
    TOTAL_VALUE,
    CLOSED_WITH_HOLDINGS,
    UNKNOWN_STATUS,
    CLIENT_ID_MISMATCH,
    STAGING_FILE_MISSING,
    DATA_INTEGRITY,
    ACCOUNT_IMMUTABLE,
    PARTIAL_ACCOUNT_FEED,
    /** Feed {@code last_updated} is after current UTC — only historic snapshots are accepted. */
    FUTURE_LAST_UPDATED,
    TRANSIENT_EXHAUSTED,
    /** Stager unzip/checksum exhausted attempt budget (written by stager, not ETL). */
    STAGING_FAILED,
    UNKNOWN
}
