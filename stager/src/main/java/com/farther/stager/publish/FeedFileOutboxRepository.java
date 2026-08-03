package com.farther.stager.publish;

import java.sql.Timestamp;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedFileOutboxRepository {

    private static final String LOCK_UNPUBLISHED =
            """
            SELECT id, webhook_event_id, event_id, zip_file_name, file_name, client_id,
                   absolute_path, recorded_at
            FROM ops.feed_file
            WHERE published_at IS NULL
            ORDER BY id ASC
            FOR UPDATE SKIP LOCKED
            LIMIT ?
            """;

    private static final String MARK_PUBLISHED =
            """
            UPDATE ops.feed_file
            SET published_at = NOW()
            WHERE id = ?
              AND published_at IS NULL
            """;

    private final JdbcTemplate jdbcTemplate;

    public FeedFileOutboxRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public List<FeedFileOutboxRow> lockNextUnpublished(int limit) {
        int batch = Math.max(1, limit);
        return jdbcTemplate.query(
                LOCK_UNPUBLISHED,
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
                batch);
    }

    public void markPublished(long id) {
        int updated = jdbcTemplate.update(MARK_PUBLISHED, id);
        if (updated != 1) {
            throw new IllegalStateException("Failed to mark feed_file id=" + id + " published");
        }
    }

    private static OffsetDateTime toOffsetDateTime(Timestamp timestamp) {
        if (timestamp == null) {
            return null;
        }
        return timestamp.toInstant().atOffset(ZoneOffset.UTC);
    }
}
