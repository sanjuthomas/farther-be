package com.farther.ingest.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "ingest")
public record IngestProperties(DbRetry dbRetry) {
    public record DbRetry(
            int maxAttempts,
            long initialIntervalMs,
            double multiplier,
            double randomizationFactor
    ) {
    }
}
