package com.farther.stager.dlq;

import java.sql.Timestamp;
import java.time.Instant;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedDlqRepository {

    /** Live {@code "out"} sentinel matching ETL / portfolio versioning. */
    static final Instant CURRENT_OUT = Instant.parse("9999-12-31T23:59:59Z");

    static final String STAGING_FAILED = "STAGING_FAILED";

    private final JdbcTemplate jdbcTemplate;

    public FeedDlqRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Insert version 1 of a staging-failure DLQ case (no client payload — unzip never succeeded).
     */
    public void insertStagingFailed(
            String eventId,
            long webhookEventId,
            String zipFileName,
            String absolutePath,
            String detail,
            int attemptCount) {
        String safeDetail =
                detail == null || detail.isBlank() ? STAGING_FAILED : truncate(detail, 4000);
        jdbcTemplate.update(
                """
                INSERT INTO ops.feed_dlq
                    (dlq_id, version_number, status, client_id, event_id, webhook_event_id, zip_file_name,
                     file_name, absolute_path, payload, error_code, detail, attempt_count, "in", "out")
                VALUES
                    (nextval('ops.feed_dlq_dlq_id_seq'), 1, 'NEW'::ops.feed_dlq_status, NULL, ?, ?, ?, NULL, ?, NULL,
                     ?, ?, ?, NOW(), ?)
                """,
                eventId,
                webhookEventId,
                zipFileName,
                absolutePath,
                STAGING_FAILED,
                safeDetail,
                Math.max(1, attemptCount),
                Timestamp.from(CURRENT_OUT));
    }

    private static String truncate(String value, int max) {
        if (value.length() <= max) {
            return value;
        }
        return value.substring(0, max);
    }
}
