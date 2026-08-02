package com.farther.etl.config;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class EtlPropertiesTest {

    @Test
    void defaultsTopicToPortfolio() {
        EtlProperties properties = new EtlProperties();
        assertThat(properties.getTopic()).isEqualTo("portfolio");
        properties.setTopic("other");
        assertThat(properties.getTopic()).isEqualTo("other");
    }
}
