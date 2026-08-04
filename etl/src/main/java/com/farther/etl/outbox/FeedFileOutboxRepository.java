package com.farther.etl.outbox;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import org.springframework.dao.EmptyResultDataAccessException;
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
                SELECT ff.id
                FROM ops.feed_file ff
                WHERE ff.processed_at IS NULL
                  AND (
                      ff.process_claimed_at IS NULL
                      OR ff.process_claimed_at < NOW() - make_interval(secs => ?)
                  )
                ORDER BY ff.id ASC
                FOR UPDATE SKIP LOCKED
                LIMIT ?
            ) AS candidate
            WHERE target.id = candidate.id
            RETURNING target.id, target.webhook_event_id, target.event_id, target.zip_file_name,
                      target.file_name, target.client_id, target.absolute_path,
                      target.recorded_at AS feed_file_recorded_at,
                      (SELECT we.recorded_at FROM ops.webhook_event we
                       WHERE we.id = target.webhook_event_id) AS webhook_recorded_at
            """;

    private static final String MARK_PROCESSED =
            """
            UPDATE ops.feed_file
            SET processed_at = NOW(),
                process_owner = NULL,
                process_claimed_at = NULL,
                last_error = NULL,
                terminal_outcome = ?,
                payload_checksum = ?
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

    private static final String INCREMENT_ATTEMPT =
            """
            UPDATE ops.feed_file
            SET attempt_count = attempt_count + 1,
                last_error = ?
            WHERE id = ?
              AND process_owner = ?
              AND processed_at IS NULL
            RETURNING attempt_count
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
                (rs, rowNum) -> {
                    Timestamp webhookTs = rs.getTimestamp("webhook_recorded_at");
                    Instant webhookRecordedAt = webhookTs == null ? null : webhookTs.toInstant();
                    Timestamp feedTs = rs.getTimestamp("feed_file_recorded_at");
                    Instant feedFileRecordedAt = feedTs == null ? null : feedTs.toInstant();
                    return new FeedFileOutboxRow(
                            rs.getLong("id"),
                            rs.getLong("webhook_event_id"),
                            rs.getString("event_id"),
                            rs.getString("zip_file_name"),
                            rs.getString("file_name"),
                            rs.getString("client_id"),
                            rs.getString("absolute_path"),
                            webhookRecordedAt,
                            feedFileRecordedAt);
                },
                owner,
                lease,
                batch);
    }

    /**
     * Marks the claimed row processed with a durable terminal outcome (and optional payload
     * checksum for loaded / duplicate_payload).
     */
    public void markProcessed(
            long id, String owner, String terminalOutcome, String payloadChecksum) {
        int updated =
                jdbcTemplate.update(MARK_PROCESSED, terminalOutcome, payloadChecksum, id, owner);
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

    /**
     * Bumps {@code attempt_count} while the row is still claimed. Returns the new count, or empty
     * when the claim was lost.
     */
    public java.util.OptionalInt incrementAttempt(long id, String owner, String lastError) {
        try {
            Integer count =
                    jdbcTemplate.queryForObject(
                            INCREMENT_ATTEMPT, Integer.class, truncate(lastError, 4000), id, owner);
            return count == null ? java.util.OptionalInt.empty() : java.util.OptionalInt.of(count);
        } catch (EmptyResultDataAccessException ex) {
            return java.util.OptionalInt.empty();
        }
    }

    private static String truncate(String value, int max) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.length() <= max ? value : value.substring(0, max);
    }
}
