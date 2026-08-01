package com.farther.ingest.webhook;

public record FeedArrivedResponse(String eventId, String status, String message) {

    public static FeedArrivedResponse accepted(String eventId) {
        return new FeedArrivedResponse(eventId, "accepted", null);
    }

    public static FeedArrivedResponse rejected(String eventId, String message) {
        return new FeedArrivedResponse(eventId, "rejected", message);
    }
}
