package com.farther.ingest.webhook;

import java.nio.file.Path;

final class FeedFileReadException extends FeedVerificationException {

    FeedFileReadException(Path path, Throwable cause) {
        this(null, path, cause);
    }

    FeedFileReadException(String eventId, Path path, Throwable cause) {
        super(eventId, "rejected", "Failed to read feed file: " + path, cause);
    }
}
