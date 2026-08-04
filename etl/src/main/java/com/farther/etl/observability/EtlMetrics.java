package com.farther.etl.observability;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Duration;
import java.util.concurrent.TimeUnit;

/** Micrometer SLIs for outbox claim → portfolio load / DLQ and pipeline E2E. */
public final class EtlMetrics {

    public static final String FEED_FILE = "farther.etl.feed_file";

    /**
     * Webhook accept ({@code ops.webhook_event.recorded_at}) → portfolio available (ETL marks
     * {@code feed_file.processed_at} after a successful load or duplicate-payload skip).
     */
    public static final String PIPELINE_E2E = "farther.pipeline.e2e";

    private EtlMetrics() {}

    public static void recordFeedFile(
            MeterRegistry registry, String outcome, String errorCode, long nanos) {
        Timer.builder(FEED_FILE)
                .description("ETL feed_file process latency (load, duplicate skip, or DLQ)")
                .tag("outcome", outcome)
                .tag("error_code", errorCode == null || errorCode.isBlank() ? "none" : errorCode)
                .register(registry)
                .record(nanos, TimeUnit.NANOSECONDS);
    }

    /**
     * Records end-to-end pipeline latency for OpenSLO (99% under 30s, 30-day rolling). Histogram
     * includes an explicit {@code le="30"} bucket.
     */
    public static void recordPipelineE2e(MeterRegistry registry, Duration elapsed) {
        if (elapsed == null || elapsed.isNegative()) {
            return;
        }
        Timer.builder(PIPELINE_E2E)
                .description("Feed arrived (webhook recorded_at) to data available (ETL processed)")
                .serviceLevelObjectives(
                        Duration.ofMillis(500),
                        Duration.ofSeconds(1),
                        Duration.ofSeconds(5),
                        Duration.ofSeconds(15),
                        Duration.ofSeconds(30))
                .minimumExpectedValue(Duration.ofMillis(1))
                .maximumExpectedValue(Duration.ofMinutes(5))
                .register(registry)
                .record(elapsed);
    }
}
