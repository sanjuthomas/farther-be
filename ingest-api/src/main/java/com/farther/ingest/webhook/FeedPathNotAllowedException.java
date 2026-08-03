package com.farther.ingest.webhook;

import java.nio.file.Path;

public final class FeedPathNotAllowedException extends FeedVerificationException {

    public FeedPathNotAllowedException(String eventId, Path absolutePath, Path landingRoot) {
        super(
                eventId,
                "rejected",
                "Feed absolute_path must be under landing root "
                        + landingRoot
                        + ": "
                        + absolutePath);
    }
}
