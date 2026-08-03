package com.farther.etl.config;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class EtlPropertiesTest {

    @Test
    void defaultsOutboxSettings() {
        EtlProperties properties = new EtlProperties();
        assertThat(properties.getOutboxBatchSize()).isEqualTo(100);
        assertThat(properties.outboxLeaseSeconds()).isEqualTo(600L);
        properties.setOutboxBatchSize(50);
        properties.setOutboxLeaseMs(30_000L);
        assertThat(properties.getOutboxBatchSize()).isEqualTo(50);
        assertThat(properties.outboxLeaseSeconds()).isEqualTo(30L);
    }
}
