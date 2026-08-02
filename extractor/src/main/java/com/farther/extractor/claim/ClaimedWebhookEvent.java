package com.farther.extractor.claim;

import java.nio.file.Path;

public record ClaimedWebhookEvent(
        long id,
        String eventId,
        Path absolutePath,
        String owner
) {
}
