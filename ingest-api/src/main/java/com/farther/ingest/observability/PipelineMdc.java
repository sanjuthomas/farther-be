package com.farther.ingest.observability;

import org.slf4j.MDC;

/** Correlation fields for logs (not metric tags — keep Prometheus cardinality low). */
public final class PipelineMdc {

    public static final String EVENT_ID = "event_id";

    private PipelineMdc() {}

    public static void putEventId(String eventId) {
        if (eventId != null && !eventId.isBlank()) {
            MDC.put(EVENT_ID, eventId);
        }
    }

    public static void clear() {
        MDC.clear();
    }
}
