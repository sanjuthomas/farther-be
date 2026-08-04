package com.farther.stager.claim;

import java.nio.file.Path;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

@Repository
public class WebhookEventClaimRepository {

    private static final int MAX_ERROR_LENGTH = 2000;

    private static final String CLAIM_ONE =
            """
            UPDATE ops.webhook_event AS target
            SET status = 'PROCESSING'::ops.webhook_event_status,
                owner = ?,
                claimed_at = NOW()
            FROM (
                SELECT id
                FROM ops.webhook_event
                WHERE status = 'ACCEPTED'::ops.webhook_event_status
                ORDER BY recorded_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            ) AS candidate
            WHERE target.id = candidate.id
            RETURNING target.id, target.event_id, target.absolute_path, target.checksum,
                      target.checksum_algorithm, target.owner, target.attempt_count,
                      target.recorded_at
            """;

    private static final String MARK_PROCESSED =
            """
            UPDATE ops.webhook_event
            SET status = 'PROCESSED'::ops.webhook_event_status,
                processed_at = NOW(),
                last_error = NULL
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            """;

    private static final String RELEASE_TO_ACCEPTED =
            """
            UPDATE ops.webhook_event
            SET status = 'ACCEPTED'::ops.webhook_event_status,
                owner = NULL,
                claimed_at = NULL,
                processed_at = NULL,
                last_error = COALESCE(?, last_error)
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            """;

    private static final String INCREMENT_UNZIP_ATTEMPT =
            """
            UPDATE ops.webhook_event
            SET attempt_count = attempt_count + 1,
                last_error = ?
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            RETURNING attempt_count
            """;

    private static final String MARK_FAILED =
            """
            UPDATE ops.webhook_event
            SET status = 'FAILED'::ops.webhook_event_status,
                failed_at = NOW(),
                owner = NULL,
                claimed_at = NULL,
                processed_at = NULL,
                last_error = COALESCE(?, last_error)
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            """;

    private static final String RECLAIM_STALE_PROCESSING =
            """
            UPDATE ops.webhook_event
            SET status = 'ACCEPTED'::ops.webhook_event_status,
                owner = NULL,
                claimed_at = NULL,
                last_error = ?
            WHERE status = 'PROCESSING'::ops.webhook_event_status
              AND claimed_at IS NOT NULL
              AND claimed_at < NOW() - make_interval(secs => ?)
            RETURNING id
            """;

    private static final String STALE_RECLAIM_ERROR =
            "Reclaimed stale PROCESSING claim after lease expiry";

    /**
     * Transaction-scoped advisory lock key for the stale-claim sweeper (stable across replicas).
     * Must be acquired with {@code pg_try_advisory_xact_lock} inside an open transaction.
     */
    static final long STALE_CLAIM_SWEEP_LOCK_KEY = 802_260_803_000_001L;

    private static final String TRY_ADVISORY_XACT_LOCK = "SELECT pg_try_advisory_xact_lock(?)";

    private final JdbcTemplate jdbcTemplate;
    private final TransactionTemplate transactionTemplate;

    public WebhookEventClaimRepository(
            JdbcTemplate jdbcTemplate, PlatformTransactionManager transactionManager) {
        this.jdbcTemplate = jdbcTemplate;
        this.transactionTemplate = new TransactionTemplate(transactionManager);
    }

    public Optional<ClaimedWebhookEvent> claimNextAccepted(String owner) {
        try {
            return Optional.ofNullable(
                    jdbcTemplate.queryForObject(
                            CLAIM_ONE,
                            (rs, rowNum) -> {
                                Timestamp recorded = rs.getTimestamp("recorded_at");
                                Instant recordedAt = recorded == null ? null : recorded.toInstant();
                                return new ClaimedWebhookEvent(
                                        rs.getLong("id"),
                                        rs.getString("event_id"),
                                        Path.of(rs.getString("absolute_path")),
                                        rs.getString("checksum"),
                                        rs.getString("checksum_algorithm"),
                                        rs.getString("owner"),
                                        rs.getInt("attempt_count"),
                                        recordedAt);
                            },
                            owner));
        } catch (EmptyResultDataAccessException ex) {
            return Optional.empty();
        }
    }

    public void markProcessed(long id, String owner) {
        int updated = jdbcTemplate.update(MARK_PROCESSED, id, owner);
        if (updated != 1) {
            throw new IllegalStateException(
                    "Failed to mark webhook_event id=" + id + " PROCESSED for owner=" + owner);
        }
    }

    public void releaseToAccepted(long id, String owner, String lastError) {
        jdbcTemplate.update(RELEASE_TO_ACCEPTED, truncate(lastError), id, owner);
    }

    /**
     * Increments unzip failure attempt_count while still PROCESSING.
     *
     * @return new attempt_count, or 0 if the row was not updated
     */
    public int incrementUnzipAttempt(long id, String owner, String lastError) {
        try {
            Integer attempts =
                    jdbcTemplate.queryForObject(
                            INCREMENT_UNZIP_ATTEMPT, Integer.class, truncate(lastError), id, owner);
            return attempts == null ? 0 : attempts;
        } catch (EmptyResultDataAccessException ex) {
            return 0;
        }
    }

    public void markFailed(long id, String owner, String lastError) {
        int updated = jdbcTemplate.update(MARK_FAILED, truncate(lastError), id, owner);
        if (updated != 1) {
            throw new IllegalStateException(
                    "Failed to mark webhook_event id=" + id + " FAILED for owner=" + owner);
        }
    }

    /**
     * Returns stale {@code PROCESSING} rows to {@code ACCEPTED} so they can be claimed again.
     *
     * <p>Does not bump {@code attempt_count} (lease expiry is not an unzip failure). Clears {@code
     * owner}/{@code claimed_at} and records a reclaim reason in {@code last_error}.
     *
     * @param maxClaimAgeSeconds claims with {@code claimed_at} older than this are reclaimed
     * @return ids that were reclaimed (empty if none)
     */
    public List<Long> reclaimStaleProcessingClaims(long maxClaimAgeSeconds) {
        long leaseSeconds = Math.max(1L, maxClaimAgeSeconds);
        return jdbcTemplate.query(
                RECLAIM_STALE_PROCESSING,
                (rs, rowNum) -> rs.getLong("id"),
                STALE_RECLAIM_ERROR,
                (int) Math.min(Integer.MAX_VALUE, leaseSeconds));
    }

    /**
     * Acquires a transaction-scoped advisory lock, then reclaims stale claims in the same TX.
     *
     * <p>Returns empty when another replica already holds the lock (this tick is skipped). A
     * present empty list means the lock was held and nothing was stale.
     */
    public Optional<List<Long>> tryReclaimStaleProcessingClaims(long maxClaimAgeSeconds) {
        return transactionTemplate.execute(
                status -> {
                    Boolean acquired =
                            jdbcTemplate.queryForObject(
                                    TRY_ADVISORY_XACT_LOCK,
                                    Boolean.class,
                                    STALE_CLAIM_SWEEP_LOCK_KEY);
                    if (!Boolean.TRUE.equals(acquired)) {
                        return Optional.empty();
                    }
                    return Optional.of(reclaimStaleProcessingClaims(maxClaimAgeSeconds));
                });
    }

    private static String truncate(String message) {
        if (message == null) {
            return null;
        }
        if (message.length() <= MAX_ERROR_LENGTH) {
            return message;
        }
        return message.substring(0, MAX_ERROR_LENGTH);
    }
}
