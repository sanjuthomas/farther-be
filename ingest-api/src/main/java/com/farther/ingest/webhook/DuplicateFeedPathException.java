package com.farther.ingest.webhook;

import java.nio.file.Path;

public final class DuplicateFeedPathException extends FeedVerificationException {

    public DuplicateFeedPathException(String eventId, Path absolutePath) {
        super(
                eventId,
                "rejected",
                "Feed file already registered for absolute_path: " + absolutePath);
    }
}
