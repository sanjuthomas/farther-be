package com.farther.stager.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "stager")
public record StagerProperties(
        String instanceId,
        Path landingDir,
        Path stagingDir,
        String kafkaTopic,
        long fixedDelayMs,
        long publishFixedDelayMs,
        int publishBatchSize,
        int maxUnzipAttempts,
        /** Max age of a PROCESSING claim before the sweeper returns it to ACCEPTED. */
        long claimLeaseMs,
        /** How often the stale-claim sweeper runs. */
        long staleClaimSweepMs,
        DbRetry dbRetry) {
    public record DbRetry(
            int maxAttempts,
            long initialIntervalMs,
            double multiplier,
            double randomizationFactor) {}

    public long claimLeaseSeconds() {
        return Math.max(1L, claimLeaseMs / 1000L);
    }
}
