package com.farther.etl.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Data
@ConfigurationProperties(prefix = "etl")
public class EtlProperties {
    /** Prefer explicit ETL_INSTANCE_ID; otherwise container hostname (unique per replica). */
    private String instanceId = "etl-1";

    private int outboxBatchSize = 100;
    private long outboxFixedDelayMs = 1000;

    /** Max age of a soft outbox claim before another replica may reclaim the row. */
    private long outboxLeaseMs = 600_000;

    private DbRetry dbRetry = new DbRetry();
    private UnknownRetry unknownRetry = new UnknownRetry();

    public long outboxLeaseSeconds() {
        return Math.max(1L, outboxLeaseMs / 1000L);
    }

    @Data
    public static class DbRetry {
        private int maxAttempts = 3;
        private long initialIntervalMs = 200;
        private double multiplier = 2.0;
        private double randomizationFactor = 0.5;
    }

    /** In-poller attempts for unclassified failures before DLQ. */
    @Data
    public static class UnknownRetry {
        private int maxAttempts = 3;
        private long initialIntervalMs = 200;
    }
}
