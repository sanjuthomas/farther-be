package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;
import org.junit.jupiter.api.Test;

class FeedWebhookServiceTest {

    private final FeedWebhookService service = new FeedWebhookService();

    @Test
    void acceptReturnsAcceptedStatusWithSameEventId() {
        FeedArrivedRequest request = new FeedArrivedRequest(
                "evt-1",
                "feed.arrived",
                Instant.parse("2026-08-01T17:40:00Z"),
                "harness",
                new FeedArrivedRequest.FeedPayload(
                        "/tmp/client-portfolio-20260801T174000Z.zip",
                        "abc123",
                        "SHA-256"));

        FeedArrivedResponse response = service.accept(request);

        assertThat(response.eventId()).isEqualTo("evt-1");
        assertThat(response.status()).isEqualTo("accepted");
    }
}
