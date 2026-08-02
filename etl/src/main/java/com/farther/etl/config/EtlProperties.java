package com.farther.etl.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Data
@ConfigurationProperties(prefix = "etl")
public class EtlProperties {
    private String topic = "portfolio";
    private DbRetry dbRetry = new DbRetry();

    @Data
    public static class DbRetry {
        private int maxAttempts = 3;
        private long initialIntervalMs = 200;
        private double multiplier = 2.0;
        private double randomizationFactor = 0.5;
    }
}
