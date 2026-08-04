package com.farther.stager.observability;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import java.time.Duration;
import java.util.concurrent.TimeUnit;

/**
 * Micrometer SLIs for staging. Mirrors harness load timing: claim = webhook recorded_at → claim;
 * process = claim → staged/failed.
 */
public final class StagerMetrics {

    /** Queue wait: {@code ops.webhook_event.recorded_at} → claim. */
    public static final String CLAIM = "farther.stager.claim";

    /** Work after claim: checksum, unzip, outbox coordinates. */
    public static final String PROCESS = "farther.stager.process";

    private StagerMetrics() {}

    public static void recordClaim(MeterRegistry registry, Duration elapsed) {
        if (elapsed == null || elapsed.isNegative()) {
            return;
        }
        Timer.builder(CLAIM)
                .description("Wait from webhook accept (recorded_at) until stager claim")
                .register(registry)
                .record(elapsed);
    }

    public static void recordProcess(MeterRegistry registry, String outcome, long nanos) {
        Timer.builder(PROCESS)
                .description("Stager process latency after claim (checksum/unzip/outbox)")
                .tag("outcome", outcome)
                .register(registry)
                .record(nanos, TimeUnit.NANOSECONDS);
    }
}
