package com.farther.ingest.webhook;

import java.nio.file.Path;

final class FeedFileNotFoundException extends FeedVerificationException {

    FeedFileNotFoundException(String eventId, Path path) {
        super(eventId, "rejected", "Feed file not found or not a regular file: " + path);
    }
}
