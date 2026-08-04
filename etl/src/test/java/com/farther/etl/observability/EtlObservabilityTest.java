package com.farther.etl.observability;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;

class EtlObservabilityTest {

    @AfterEach
    void clearMdc() {
        PipelineMdc.clear();
    }

    @Test
    void putFeedFileAndClear() {
        PipelineMdc.putFeedFile(42L, 9L, "evt-1", "CLT-1");
        assertThat(MDC.get(PipelineMdc.FEED_FILE_ID)).isEqualTo("42");
        assertThat(MDC.get(PipelineMdc.WEBHOOK_EVENT_ID)).isEqualTo("9");
        assertThat(MDC.get(PipelineMdc.EVENT_ID)).isEqualTo("evt-1");
        assertThat(MDC.get(PipelineMdc.CLIENT_ID)).isEqualTo("CLT-1");
        PipelineMdc.clear();
        assertThat(MDC.getCopyOfContextMap()).isNullOrEmpty();
    }

    @Test
    void recordFeedFileTimer() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EtlMetrics.recordFeedFile(registry, "poison", "MALFORMED_JSON", 3_000_000L);
        assertThat(
                        registry.find(EtlMetrics.FEED_FILE)
                                .tag("outcome", "poison")
                                .tag("error_code", "MALFORMED_JSON")
                                .timer()
                                .count())
                .isEqualTo(1);
    }

    @Test
    void recordPipelineE2eTimer() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EtlMetrics.recordPipelineE2e(registry, java.time.Duration.ofSeconds(12));
        assertThat(registry.find(EtlMetrics.PIPELINE_E2E).timer().count()).isEqualTo(1);
        assertThat(
                        registry.find(EtlMetrics.PIPELINE_E2E)
                                .timer()
                                .totalTime(java.util.concurrent.TimeUnit.SECONDS))
                .isEqualTo(12.0);
    }

    @Test
    void recordOutboxWaitTimer() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EtlMetrics.recordOutboxWait(registry, java.time.Duration.ofMillis(250));
        assertThat(registry.find(EtlMetrics.OUTBOX_WAIT).timer().count()).isEqualTo(1);
    }

    @Test
    void recordPipelineTerminalCounter() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EtlMetrics.recordPipelineTerminal(registry, "poison");
        EtlMetrics.recordPipelineTerminal(registry, "loaded");
        assertThat(
                        registry.find(EtlMetrics.PIPELINE_TERMINAL)
                                .tag("outcome", "poison")
                                .counter()
                                .count())
                .isEqualTo(1.0);
        assertThat(
                        registry.find(EtlMetrics.PIPELINE_TERMINAL)
                                .tag("outcome", "loaded")
                                .counter()
                                .count())
                .isEqualTo(1.0);
    }

    @Test
    void warmPipelineTerminalRegistersZeroCounters() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        EtlMetrics.warmPipelineTerminal(registry);
        assertThat(
                        registry.find(EtlMetrics.PIPELINE_TERMINAL)
                                .tag("outcome", "duplicate_payload")
                                .counter()
                                .count())
                .isEqualTo(0.0);
        EtlMetrics.recordPipelineTerminal(registry, "duplicate_payload");
        assertThat(
                        registry.find(EtlMetrics.PIPELINE_TERMINAL)
                                .tag("outcome", "duplicate_payload")
                                .counter()
                                .count())
                .isEqualTo(1.0);
    }
}
