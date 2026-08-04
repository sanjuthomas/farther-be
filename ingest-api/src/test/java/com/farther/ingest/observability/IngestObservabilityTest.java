package com.farther.ingest.observability;

import static org.assertj.core.api.Assertions.assertThat;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.slf4j.MDC;

class IngestObservabilityTest {

    @AfterEach
    void clearMdc() {
        PipelineMdc.clear();
    }

    @Test
    void putEventIdAndClear() {
        PipelineMdc.putEventId("evt-1");
        assertThat(MDC.get(PipelineMdc.EVENT_ID)).isEqualTo("evt-1");
        PipelineMdc.clear();
        assertThat(MDC.get(PipelineMdc.EVENT_ID)).isNull();
    }

    @Test
    void recordWebhookTimer() {
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        IngestMetrics.recordWebhook(registry, "accepted", "ok", 1_000_000L);
        assertThat(registry.find(IngestMetrics.WEBHOOK).tag("outcome", "accepted").timer().count())
                .isEqualTo(1);
    }
}
