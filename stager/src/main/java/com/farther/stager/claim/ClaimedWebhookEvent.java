package com.farther.stager.claim;

import java.nio.file.Path;
import java.time.Instant;

public record ClaimedWebhookEvent(
        long id,
        String eventId,
        Path absolutePath,
        String checksum,
        String checksumAlgorithm,
        String owner,
        int attemptCount,
        Instant recordedAt) {}
