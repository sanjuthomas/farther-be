package com.farther.stager.observability;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;

class StagerObservabilityTest {

    @AfterEach
    void clearMdc() {
        PipelineMdc.clear();
    }

    @Test
    void putWebhookAndClear() {
        PipelineMdc.putWebhook(9L, "evt-1");
        assertThat(MDC.get(PipelineMdc.WEBHOOK_EVENT_ID)).isEqualTo("9");
        assertThat(MDC.get(PipelineMdc.EVENT_ID)).isEqualTo("evt-1");
        PipelineMdc.clear();
        assertThat(MDC.getCopyOfContextMap()).isNullOrEmpty();
    }

    @Test
    void recordClaimAndProcessTimers() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        StagerMetrics.recordClaim(registry, java.time.Duration.ofMillis(25));
        StagerMetrics.recordProcess(registry, "staged", 2_000_000L);
        assertThat(registry.find(StagerMetrics.CLAIM).timer().count()).isEqualTo(1);
        assertThat(registry.find(StagerMetrics.PROCESS).tag("outcome", "staged").timer().count())
                .isEqualTo(1);
    }
}
