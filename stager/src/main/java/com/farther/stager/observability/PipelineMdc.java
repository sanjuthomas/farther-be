package com.farther.stager.observability;

import org.slf4j.MDC;

/** Correlation fields for logs (not metric tags — keep Prometheus cardinality low). */
public final class PipelineMdc {

    public static final String EVENT_ID = "event_id";
    public static final String WEBHOOK_EVENT_ID = "webhook_event_id";

    private PipelineMdc() {}

    public static void putWebhook(long webhookEventId, String eventId) {
        MDC.put(WEBHOOK_EVENT_ID, Long.toString(webhookEventId));
        if (eventId != null && !eventId.isBlank()) {
            MDC.put(EVENT_ID, eventId);
        }
    }

    public static void clear() {
        MDC.clear();
    }
}
