package com.farther.stager.claim;

import java.nio.file.Path;
import java.util.Optional;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class WebhookEventClaimRepository {

    private static final String CLAIM_ONE = """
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
            RETURNING target.id, target.event_id, target.absolute_path, target.owner
            """;

    private static final String MARK_PROCESSED = """
            UPDATE ops.webhook_event
            SET status = 'PROCESSED'::ops.webhook_event_status,
                processed_at = NOW()
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            """;

    private static final String RELEASE_TO_ACCEPTED = """
            UPDATE ops.webhook_event
            SET status = 'ACCEPTED'::ops.webhook_event_status,
                owner = NULL,
                claimed_at = NULL,
                processed_at = NULL
            WHERE id = ?
              AND owner = ?
              AND status = 'PROCESSING'::ops.webhook_event_status
            """;

    private final JdbcTemplate jdbcTemplate;

    public WebhookEventClaimRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public Optional<ClaimedWebhookEvent> claimNextAccepted(String owner) {
        try {
            return Optional.ofNullable(jdbcTemplate.queryForObject(
                    CLAIM_ONE,
                    (rs, rowNum) -> new ClaimedWebhookEvent(
                            rs.getLong("id"),
                            rs.getString("event_id"),
                            Path.of(rs.getString("absolute_path")),
                            rs.getString("owner")),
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

    public void releaseToAccepted(long id, String owner) {
        jdbcTemplate.update(RELEASE_TO_ACCEPTED, id, owner);
    }
}
