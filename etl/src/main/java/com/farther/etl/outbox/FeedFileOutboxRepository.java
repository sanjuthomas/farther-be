package com.farther.etl.outbox;

import java.sql.Timestamp;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedFileOutboxRepository {

    private static final String CLAIM_UNPROCESSED =
            """
            UPDATE ops.feed_file AS target
            SET process_owner = ?,
                process_claimed_at = NOW()
            FROM (
                SELECT id
                FROM ops.feed_file
                WHERE processed_at IS NULL
                  AND (
                      process_claimed_at IS NULL
                      OR process_claimed_at < NOW() - make_interval(secs => ?)
                  )
                ORDER BY id ASC
                FOR UPDATE SKIP LOCKED
                LIMIT ?
            ) AS candidate
            WHERE target.id = candidate.id
            RETURNING target.id, target.webhook_event_id, target.event_id, target.zip_file_name,
                      target.file_name, target.client_id, target.absolute_path, target.recorded_at
            """;

    private static final String MARK_PROCESSED =
            """
            UPDATE ops.feed_file
            SET processed_at = NOW(),
                process_owner = NULL,
                process_claimed_at = NULL
            WHERE id = ?
              AND process_owner = ?
              AND processed_at IS NULL
            """;

    private static final String RELEASE_CLAIM =
            """
            UPDATE ops.feed_file
            SET process_owner = NULL,
                process_claimed_at = NULL
            WHERE id = ?
              AND process_owner = ?
              AND processed_at IS NULL
            """;

    private static final String HEARTBEAT =
            """
            UPDATE ops.feed_file
            SET process_claimed_at = NOW()
            WHERE id = ?
              AND process_owner = ?
              AND processed_at IS NULL
            """;

    private final JdbcTemplate jdbcTemplate;

    public FeedFileOutboxRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Soft-claims unprocessed rows for {@code owner}. Row locks are released when this statement's
     * transaction commits — load + {@link #markProcessed} run in a later transaction.
     */
    public List<FeedFileOutboxRow> claimUnprocessed(String owner, int limit, long leaseSeconds) {
        int batch = Math.max(1, limit);
        int lease = (int) Math.min(Integer.MAX_VALUE, Math.max(1L, leaseSeconds));
        return jdbcTemplate.query(
                CLAIM_UNPROCESSED,
                (rs, rowNum) ->
                        new FeedFileOutboxRow(
                                rs.getLong("id"),
                                rs.getLong("webhook_event_id"),
                                rs.getString("event_id"),
                                rs.getString("zip_file_name"),
                                rs.getString("file_name"),
                                rs.getString("client_id"),
                                rs.getString("absolute_path"),
                                toOffsetDateTime(rs.getTimestamp("recorded_at"))),
                owner,
                lease,
                batch);
    }

    public void markProcessed(long id, String owner) {
        int updated = jdbcTemplate.update(MARK_PROCESSED, id, owner);
        if (updated != 1) {
            throw new IllegalStateException(
                    "Failed to mark feed_file id=" + id + " processed for owner=" + owner);
        }
    }

    public void releaseClaim(long id, String owner) {
        jdbcTemplate.update(RELEASE_CLAIM, id, owner);
    }

    /**
     * Extends the soft-claim lease. Returns {@code false} when the row is no longer owned by {@code
     * owner} (stolen or already processed).
     */
    public boolean heartbeat(long id, String owner) {
        return jdbcTemplate.update(HEARTBEAT, id, owner) == 1;
    }

    private static OffsetDateTime toOffsetDateTime(Timestamp timestamp) {
        if (timestamp == null) {
            return null;
        }
        return timestamp.toInstant().atOffset(ZoneOffset.UTC);
    }
}
