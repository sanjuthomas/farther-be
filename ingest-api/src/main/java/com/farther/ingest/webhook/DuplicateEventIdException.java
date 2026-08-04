package com.farther.ingest.webhook;

public final class DuplicateEventIdException extends FeedVerificationException {

    public DuplicateEventIdException(String eventId, String absolutePath) {
        super(
                eventId,
                "event_id already registered with a different absolute_path: " + absolutePath);
    }
}
