package com.farther.ingest.webhook;

abstract class FeedVerificationException extends RuntimeException {

    private final String eventId;

    protected FeedVerificationException(String eventId, String message) {
        super(message);
        this.eventId = eventId;
    }

    protected FeedVerificationException(String eventId, String message, Throwable cause) {
        super(message, cause);
        this.eventId = eventId;
    }

    String eventId() {
        return eventId;
    }
}
