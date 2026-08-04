package com.farther.etl.observability;

import org.slf4j.MDC;

/** Correlation fields for logs (not metric tags — keep Prometheus cardinality low). */
public final class PipelineMdc {

    public static final String EVENT_ID = "event_id";
    public static final String CLIENT_ID = "client_id";
    public static final String FEED_FILE_ID = "feed_file_id";
    public static final String WEBHOOK_EVENT_ID = "webhook_event_id";

    private PipelineMdc() {}

    public static void putFeedFile(
            long feedFileId, Long webhookEventId, String eventId, String clientId) {
        MDC.put(FEED_FILE_ID, Long.toString(feedFileId));
        if (webhookEventId != null) {
            MDC.put(WEBHOOK_EVENT_ID, Long.toString(webhookEventId));
        }
        if (eventId != null && !eventId.isBlank()) {
            MDC.put(EVENT_ID, eventId);
        }
        if (clientId != null && !clientId.isBlank()) {
            MDC.put(CLIENT_ID, clientId);
        }
    }

    public static void clear() {
        MDC.clear();
    }
}
