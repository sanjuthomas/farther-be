package com.farther.ingest.ops;

import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.ingest.webhook.FeedArrivedRequest;
import java.sql.Timestamp;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.ObjectMapper;

class JdbcWebhookEventRepositoryTest {

    private final JdbcTemplate jdbcTemplate = Mockito.mock(JdbcTemplate.class);
    private final ObjectMapper objectMapper = Mockito.mock(ObjectMapper.class);
    private final JdbcWebhookEventRepository repository =
            new JdbcWebhookEventRepository(jdbcTemplate, objectMapper);

    @Test
    void saveAcceptedInsertsWithExpectedBindValues() {
        FeedArrivedRequest request =
                new FeedArrivedRequest(
                        "evt-1",
                        "feed.arrived",
                        Instant.parse("2026-08-01T17:40:00Z"),
                        "harness",
                        new FeedArrivedRequest.FeedPayload("/tmp/feed.zip", "abc123", "SHA-256"));
        when(objectMapper.writeValueAsString(request)).thenReturn("{\"event_id\":\"evt-1\"}");

        repository.saveAccepted(request);

        verify(jdbcTemplate)
                .update(
                        contains("INSERT INTO ops.webhook_event"),
                        eq("evt-1"),
                        eq("feed.arrived"),
                        eq(Timestamp.from(Instant.parse("2026-08-01T17:40:00Z"))),
                        eq("harness"),
                        eq("/tmp/feed.zip"),
                        eq("abc123"),
                        eq("SHA-256"),
                        eq("{\"event_id\":\"evt-1\"}"),
                        any(Timestamp.class));
    }

    @Test
    void saveAcceptedWrapsJsonFailures() {
        FeedArrivedRequest request =
                new FeedArrivedRequest(
                        "evt-1",
                        "feed.arrived",
                        Instant.parse("2026-08-01T17:40:00Z"),
                        "harness",
                        new FeedArrivedRequest.FeedPayload("/tmp/feed.zip", "abc123", "SHA-256"));
        when(objectMapper.writeValueAsString(request)).thenThrow(new JacksonException("boom") {});

        assertThatThrownBy(() -> repository.saveAccepted(request))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("evt-1");
    }
}
