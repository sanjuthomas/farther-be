package com.farther.etl.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Data
@ConfigurationProperties(prefix = "etl")
public class EtlProperties {
    private String topic = "portfolio";
    private DbRetry dbRetry = new DbRetry();
    private UnknownRetry unknownRetry = new UnknownRetry();

    @Data
    public static class DbRetry {
        private int maxAttempts = 3;
        private long initialIntervalMs = 200;
        private double multiplier = 2.0;
        private double randomizationFactor = 0.5;
    }

    /** Kafka delivery attempts for unclassified failures before DLQ (configurable). */
    @Data
    public static class UnknownRetry {
        private int maxAttempts = 3;
        private long initialIntervalMs = 200;
    }
}
