package com.farther.ingest.webhook;

abstract class FeedVerificationException extends RuntimeException {

    private final String eventId;
    private final String status;

    protected FeedVerificationException(String eventId, String status, String message) {
        super(message);
        this.eventId = eventId;
        this.status = status;
    }

    protected FeedVerificationException(
            String eventId, String status, String message, Throwable cause) {
        super(message, cause);
        this.eventId = eventId;
        this.status = status;
    }

    String eventId() {
        return eventId;
    }

    String status() {
        return status;
    }
}
