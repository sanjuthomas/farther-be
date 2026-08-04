package com.farther.etl.observability;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Duration;
import java.util.concurrent.TimeUnit;

/** Micrometer SLIs for outbox claim → portfolio load / DLQ and pipeline E2E. */
public final class EtlMetrics {

    public static final String FEED_FILE = "farther.etl.feed_file";

    /** Queue wait: {@code ops.feed_file.recorded_at} → ETL claim/process start. */
    public static final String OUTBOX_WAIT = "farther.etl.outbox_wait";

    /**
     * Webhook accept ({@code ops.webhook_event.recorded_at}) → portfolio available (ETL marks
     * {@code feed_file.processed_at} after a successful load or duplicate-payload skip).
     * Intentionally success-only — poison / exhausted must not pollute the latency SLO.
     */
    public static final String PIPELINE_E2E = "farther.pipeline.e2e";

    /**
     * Terminal feed_file outcomes for availability SLI (success and durable failure). Does not
     * include claim_lost / transient_release.
     */
    public static final String PIPELINE_TERMINAL = "farther.pipeline.terminal";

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

    public static void recordOutboxWait(MeterRegistry registry, Duration elapsed) {
        if (elapsed == null || elapsed.isNegative()) {
            return;
        }
        Timer.builder(OUTBOX_WAIT)
                .description("Outbox queue wait (feed_file.recorded_at → ETL process start)")
                .serviceLevelObjectives(
                        Duration.ofMillis(100),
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

    /**
     * Records end-to-end pipeline latency for OpenSLO (99% under 30s, 30-day rolling). Histogram
     * includes an explicit {@code le="30"} bucket. Success / duplicate only.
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

    /**
     * Registers terminal outcome counters at zero so Prometheus scrapes see {@code 0} before the
     * first event. Without this, a rare {@code duplicate_payload} can first appear already at
     * {@code 1}, and {@code increase()} over any window stays {@code 0}.
     */
    public static void warmPipelineTerminal(MeterRegistry registry) {
        for (String outcome :
                new String[] {
                    "loaded", "duplicate_payload", "poison", "transient_exhausted", "unknown"
                }) {
            Counter.builder(PIPELINE_TERMINAL)
                    .description("Terminal ETL feed_file outcomes (success or durable failure)")
                    .tag("outcome", outcome)
                    .register(registry);
        }
    }

    /** Counts terminal feed_file outcomes for availability / error-budget SLIs. */
    public static void recordPipelineTerminal(MeterRegistry registry, String outcome) {
        Counter.builder(PIPELINE_TERMINAL)
                .description("Terminal ETL feed_file outcomes (success or durable failure)")
                .tag("outcome", outcome == null || outcome.isBlank() ? "unknown" : outcome)
                .register(registry)
                .increment();
    }
}
