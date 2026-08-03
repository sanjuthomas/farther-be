package com.farther.ingest.webhook;

import java.nio.file.Path;

final class FeedZipTooLargeException extends FeedVerificationException {

    FeedZipTooLargeException(String eventId, Path absolutePath, long sizeBytes, long maxBytes) {
        super(
                eventId,
                "rejected",
                "Feed zip too large: path="
                        + absolutePath
                        + " sizeBytes="
                        + sizeBytes
                        + " maxBytes="
                        + maxBytes);
    }
}
