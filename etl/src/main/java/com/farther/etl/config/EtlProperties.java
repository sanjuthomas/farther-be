package com.farther.etl.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Data
@ConfigurationProperties(prefix = "etl")
public class EtlProperties {
    /** Prefer explicit ETL_INSTANCE_ID; otherwise container hostname (unique per replica). */
    private String instanceId = "etl-1";

    private int outboxBatchSize = 20;
    private long outboxFixedDelayMs = 1000;

    /** Max age of a soft outbox claim before another replica may reclaim the row (~2× E2E SLO). */
    private long outboxLeaseMs = 60_000;

    private DbRetry dbRetry = new DbRetry();
    private UnknownRetry unknownRetry = new UnknownRetry();

    /** Across-poll budget for classified transient failures before TRANSIENT_EXHAUSTED DLQ. */
    private TransientRetry transientRetry = new TransientRetry();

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

    /** Across-poll attempts for transient DB/version conflicts before TRANSIENT_EXHAUSTED DLQ. */
    @Data
    public static class TransientRetry {
        private int maxAttempts = 3;
    }
}
