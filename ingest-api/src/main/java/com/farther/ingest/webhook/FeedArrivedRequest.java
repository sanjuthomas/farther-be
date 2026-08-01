package com.farther.ingest.webhook;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import java.time.Instant;

public record FeedArrivedRequest(
        @NotBlank String eventId,
        @NotBlank String eventType,
        @NotNull Instant occurredAt,
        @NotBlank String source,
        @NotNull @Valid FeedPayload feed
) {
    public record FeedPayload(
            @NotBlank String absolutePath,
            @NotBlank String checksum,
            @NotBlank @SupportedChecksumAlgorithm String checksumAlgorithm
    ) {
    }
}
