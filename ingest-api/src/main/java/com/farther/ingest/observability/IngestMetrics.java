package com.farther.ingest.observability;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.util.concurrent.TimeUnit;

/** Micrometer SLIs for the ingest webhook boundary (low-cardinality tags only). */
public final class IngestMetrics {

    public static final String WEBHOOK = "farther.ingest.webhook";

    private IngestMetrics() {}

    public static void recordWebhook(
            MeterRegistry registry, String outcome, String reason, long nanos) {
        Timer.builder(WEBHOOK)
                .description("Client portfolio feed webhook accept latency")
                .tag("outcome", outcome)
                .tag("reason", reason)
                .register(registry)
                .record(nanos, TimeUnit.NANOSECONDS);
    }
}
