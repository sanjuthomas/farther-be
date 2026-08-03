package com.farther.ingest.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties(prefix = "ingest")
public record IngestProperties(
        Path landingDir,
        @DefaultValue("10485760") long maxZipBytes,
        DbRetry dbRetry) {
    public record DbRetry(
            int maxAttempts,
            long initialIntervalMs,
            double multiplier,
            double randomizationFactor) {}
}
