package com.farther.ingest.ops;

import com.farther.ingest.webhook.FeedArrivedRequest;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;

@Repository
public class JdbcWebhookEventRepository implements WebhookEventRepository {

    private static final String INSERT_ACCEPTED =
            """
            INSERT INTO ops.webhook_event (
                event_id,
                event_type,
                occurred_at,
                source,
                absolute_path,
                checksum,
                checksum_algorithm,
                payload,
                status,
                recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?::jsonb, 'ACCEPTED'::ops.webhook_event_status, ?)
            """;

    private static final String FIND_ABSOLUTE_PATH_BY_EVENT_ID =
            """
            SELECT absolute_path
              FROM ops.webhook_event
             WHERE event_id = ?
            """;

    private final JdbcTemplate jdbcTemplate;
    private final ObjectMapper objectMapper;

    public JdbcWebhookEventRepository(JdbcTemplate jdbcTemplate, ObjectMapper objectMapper) {
        this.jdbcTemplate = jdbcTemplate;
        this.objectMapper = objectMapper;
    }

    @Override
    public void saveAccepted(FeedArrivedRequest request) {
        Instant recordedAt = Instant.now();
        jdbcTemplate.update(
                INSERT_ACCEPTED,
                request.eventId(),
                request.eventType(),
                Timestamp.from(request.occurredAt()),
                request.source(),
                request.feed().absolutePath(),
                request.feed().checksum(),
                request.feed().checksumAlgorithm(),
                toJson(request),
                Timestamp.from(recordedAt));
    }

    @Override
    public Optional<String> findAbsolutePathByEventId(String eventId) {
        List<String> rows =
                jdbcTemplate.query(
                        FIND_ABSOLUTE_PATH_BY_EVENT_ID,
                        (rs, rowNum) -> rs.getString("absolute_path"),
                        eventId);
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        return Optional.ofNullable(rows.getFirst());
    }

    private String toJson(FeedArrivedRequest request) {
        try {
            return objectMapper.writeValueAsString(request);
        } catch (JacksonException ex) {
            throw new IllegalStateException(
                    "Failed to serialize webhook payload for eventId=" + request.eventId(), ex);
        }
    }
}
