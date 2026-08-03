package com.farther.ingest.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "ingest")
public record IngestProperties(Path landingDir, DbRetry dbRetry) {
    public record DbRetry(
            int maxAttempts,
            long initialIntervalMs,
            double multiplier,
            double randomizationFactor) {}
}
