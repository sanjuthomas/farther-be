package com.farther.stager.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "stager")
public record StagerProperties(
        String instanceId,
        Path stagingDir,
        long fixedDelayMs,
        int maxUnzipAttempts,
        DbRetry dbRetry
) {
    public record DbRetry(
            int maxAttempts,
            long initialIntervalMs,
            double multiplier,
            double randomizationFactor
    ) {
    }
}
