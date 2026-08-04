package com.farther.etl.outbox;

import com.farther.etl.config.EtlProperties;
import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.FeedFailureClassifier;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.feed.FeedFileMessage;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.DuplicatePayloadException;
import com.farther.etl.load.PortfolioLoadService;
import com.farther.etl.observability.EtlMetrics;
import com.farther.etl.observability.PipelineMdc;
import io.github.resilience4j.retry.Retry;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.OptionalInt;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Drains the feed_file outbox.
 *
 * <ol>
 *   <li>Short TX: soft-claim unprocessed rows ({@code SKIP LOCKED})
 *   <li>Per row (isolated): heartbeat lease, then load portfolio (or durable DLQ) + set {@code
 *       processed_at}; transient failures burn {@code attempt_count} then release (or
 *       TRANSIENT_EXHAUSTED DLQ); skip if claim was stolen
 * </ol>
 *
 * <p>Portfolio and ops share one database, so load completion and {@code processed_at} commit
 * together.
 */
@Slf4j
@Component
public class FeedFileOutboxPoller {

    private final FeedFileOutboxRepository outboxRepository;
    private final PortfolioLoadService portfolioLoadService;
    private final FeedDlqService feedDlqService;
    private final EtlProperties properties;
    private final Retry dbRetry;
    private final TransactionTemplate tx;
    private final MeterRegistry meterRegistry;

    public FeedFileOutboxPoller(
            FeedFileOutboxRepository outboxRepository,
            PortfolioLoadService portfolioLoadService,
            FeedDlqService feedDlqService,
            EtlProperties properties,
            @Qualifier("dbRetry") Retry dbRetry,
            PlatformTransactionManager transactionManager,
            MeterRegistry meterRegistry) {
        this.outboxRepository = outboxRepository;
        this.portfolioLoadService = portfolioLoadService;
        this.feedDlqService = feedDlqService;
        this.properties = properties;
        this.dbRetry = dbRetry;
        this.tx = new TransactionTemplate(transactionManager);
        this.meterRegistry = meterRegistry;
    }

    @Scheduled(fixedDelayString = "${etl.outbox-fixed-delay-ms:1000}")
    public void drainOutbox() {
        String owner = properties.getInstanceId();
        List<FeedFileOutboxRow> claimed =
                tx.execute(
                        status ->
                                outboxRepository.claimUnprocessed(
                                        owner,
                                        properties.getOutboxBatchSize(),
                                        properties.outboxLeaseSeconds()));
        if (claimed == null || claimed.isEmpty()) {
            return;
        }

        int processed = 0;
        for (FeedFileOutboxRow row : claimed) {
            try {
                if (processClaimed(row, owner)) {
                    processed++;
                }
            } catch (Exception ex) {
                // P1-A: never abort the rest of the batch; release so the row is not stranded.
                log.error(
                        "Unexpected failure processing feed_file id={}; releasing claim",
                        row.id(),
                        ex);
                releaseClaim(row.id(), owner);
            }
        }

        if (processed > 0) {
            log.info("Processed {}/{} claimed feed_file row(s)", processed, claimed.size());
        }
    }

    /**
     * @return true when the row was marked processed (loaded or DLQ'd)
     */
    private boolean processClaimed(FeedFileOutboxRow row, String owner) {
        recordOutboxWait(row);
        long start = System.nanoTime();
        PipelineMdc.putFeedFile(row.id(), row.webhookEventId(), row.eventId(), row.clientId());
        try {
            return processClaimedInternal(row, owner, start);
        } finally {
            PipelineMdc.clear();
        }
    }

    private boolean processClaimedInternal(FeedFileOutboxRow row, String owner, long startNanos) {
        Boolean stillOwned = tx.execute(status -> outboxRepository.heartbeat(row.id(), owner));
        if (!Boolean.TRUE.equals(stillOwned)) {
            EtlMetrics.recordFeedFile(
                    meterRegistry, "claim_lost", null, System.nanoTime() - startNanos);
            log.info("Skipping feed_file id={} — claim lost or already processed", row.id());
            return false;
        }

        FeedFileMessage message = row.toMessage();
        int unknownMax = Math.max(1, properties.getUnknownRetry().getMaxAttempts());
        long unknownIntervalMs = Math.max(0L, properties.getUnknownRetry().getInitialIntervalMs());

        for (int attempt = 1; attempt <= unknownMax; attempt++) {
            final int attemptNumber = attempt;
            try {
                final String[] checksumHolder = new String[1];
                dbRetry.executeCheckedSupplier(
                        () -> {
                            tx.executeWithoutResult(
                                    status -> {
                                        try {
                                            checksumHolder[0] =
                                                    portfolioLoadService.loadFeedFile(message);
                                        } catch (RuntimeException runtime) {
                                            throw runtime;
                                        } catch (Exception checked) {
                                            throw new IllegalStateException(checked);
                                        }
                                        outboxRepository.markProcessed(
                                                row.id(),
                                                owner,
                                                FeedTerminalOutcome.LOADED,
                                                checksumHolder[0]);
                                    });
                            return null;
                        });
                EtlMetrics.recordFeedFile(
                        meterRegistry, "loaded", null, System.nanoTime() - startNanos);
                EtlMetrics.recordPipelineTerminal(meterRegistry, "loaded");
                recordPipelineE2e(row);
                return true;
            } catch (DuplicatePayloadException ex) {
                log.info(
                        "Duplicate payload for feed_file id={} checksum={}; marking processed",
                        row.id(),
                        ex.getChecksum());
                tx.executeWithoutResult(
                        status ->
                                outboxRepository.markProcessed(
                                        row.id(),
                                        owner,
                                        FeedTerminalOutcome.DUPLICATE_PAYLOAD,
                                        ex.getChecksum()));
                EtlMetrics.recordFeedFile(
                        meterRegistry, "duplicate_payload", null, System.nanoTime() - startNanos);
                EtlMetrics.recordPipelineTerminal(meterRegistry, "duplicate_payload");
                recordPipelineE2e(row);
                return true;
            } catch (ConcurrentVersionException ex) {
                return handleTransient(row, owner, message, ex, startNanos);
            } catch (Exception ex) {
                Throwable root = FeedFailureClassifier.root(ex);
                if (FeedFailureClassifier.isDuplicatePayload(root)
                        || FeedFailureClassifier.isDuplicatePayload(ex)) {
                    String checksum =
                            root instanceof DuplicatePayloadException dup
                                    ? dup.getChecksum()
                                    : ex instanceof DuplicatePayloadException dupEx
                                            ? dupEx.getChecksum()
                                            : null;
                    log.info(
                            "Duplicate payload for feed_file id={} checksum={}; marking processed",
                            row.id(),
                            checksum);
                    tx.executeWithoutResult(
                            status ->
                                    outboxRepository.markProcessed(
                                            row.id(),
                                            owner,
                                            FeedTerminalOutcome.DUPLICATE_PAYLOAD,
                                            checksum));
                    EtlMetrics.recordFeedFile(
                            meterRegistry,
                            "duplicate_payload",
                            null,
                            System.nanoTime() - startNanos);
                    EtlMetrics.recordPipelineTerminal(meterRegistry, "duplicate_payload");
                    recordPipelineE2e(row);
                    return true;
                }
                if (FeedFailureClassifier.isPoison(root) || FeedFailureClassifier.isPoison(ex)) {
                    String errorCode = poisonErrorCode(root, ex);
                    tx.executeWithoutResult(
                            status -> {
                                feedDlqService.recordPoison(
                                        message,
                                        root instanceof Exception ? root : ex,
                                        attemptNumber);
                                outboxRepository.markProcessed(
                                        row.id(), owner, FeedTerminalOutcome.POISON, null);
                            });
                    EtlMetrics.recordFeedFile(
                            meterRegistry, "poison", errorCode, System.nanoTime() - startNanos);
                    EtlMetrics.recordPipelineTerminal(meterRegistry, "poison");
                    return true;
                }
                if (FeedFailureClassifier.isTransient(root)
                        || FeedFailureClassifier.isTransient(ex)) {
                    return handleTransient(row, owner, message, ex, startNanos);
                }
                log.error(
                        "Unknown failure loading feed_file id={} clientId={} path={} attempt={}/{}: {}",
                        row.id(),
                        message.getClientId(),
                        message.getAbsolutePath(),
                        attemptNumber,
                        unknownMax,
                        ex.getMessage());
                if (attemptNumber >= unknownMax) {
                    tx.executeWithoutResult(
                            status -> {
                                feedDlqService.recordPoison(message, ex, attemptNumber);
                                outboxRepository.markProcessed(
                                        row.id(), owner, FeedTerminalOutcome.UNKNOWN, null);
                            });
                    EtlMetrics.recordFeedFile(
                            meterRegistry, "unknown", "UNKNOWN", System.nanoTime() - startNanos);
                    EtlMetrics.recordPipelineTerminal(meterRegistry, "unknown");
                    return true;
                }
                sleepQuietly(unknownIntervalMs);
            } catch (Throwable t) {
                if (t instanceof Error error) {
                    throw error;
                }
                throw new IllegalStateException(t);
            }
        }
        return false;
    }

    /**
     * Burns one across-poll attempt. Below budget → release claim. At budget → TRANSIENT_EXHAUSTED
     * DLQ + mark processed (ops can requeue the outbox row later).
     *
     * @return true when marked processed (exhausted)
     */
    private boolean handleTransient(
            FeedFileOutboxRow row,
            String owner,
            FeedFileMessage message,
            Exception ex,
            long startNanos) {
        int maxAttempts = Math.max(1, properties.getTransientRetry().getMaxAttempts());
        log.error(
                "Transient failure loading feed_file id={} clientId={} path={}: {}",
                row.id(),
                message.getClientId(),
                message.getAbsolutePath(),
                ex.getMessage());

        Boolean exhausted =
                tx.execute(
                        status -> {
                            OptionalInt attempts =
                                    outboxRepository.incrementAttempt(
                                            row.id(), owner, ex.getMessage());
                            if (attempts.isEmpty()) {
                                log.info(
                                        "Claim lost while recording transient for feed_file id={}",
                                        row.id());
                                return false;
                            }
                            int count = attempts.getAsInt();
                            if (count >= maxAttempts) {
                                feedDlqService.record(
                                        message,
                                        null,
                                        FeedErrorCode.TRANSIENT_EXHAUSTED,
                                        "Transient failures exhausted after "
                                                + count
                                                + " attempt(s): "
                                                + ex.getMessage(),
                                        count);
                                outboxRepository.markProcessed(
                                        row.id(),
                                        owner,
                                        FeedTerminalOutcome.TRANSIENT_EXHAUSTED,
                                        null);
                                log.error(
                                        "TRANSIENT_EXHAUSTED for feed_file id={} after {} attempt(s)",
                                        row.id(),
                                        count);
                                return true;
                            }
                            outboxRepository.releaseClaim(row.id(), owner);
                            log.warn(
                                    "Released feed_file id={} after transient attempt {}/{}",
                                    row.id(),
                                    count,
                                    maxAttempts);
                            return false;
                        });
        if (Boolean.TRUE.equals(exhausted)) {
            EtlMetrics.recordFeedFile(
                    meterRegistry,
                    "transient_exhausted",
                    FeedErrorCode.TRANSIENT_EXHAUSTED.name(),
                    System.nanoTime() - startNanos);
            EtlMetrics.recordPipelineTerminal(meterRegistry, "transient_exhausted");
            return true;
        }
        EtlMetrics.recordFeedFile(
                meterRegistry, "transient_release", null, System.nanoTime() - startNanos);
        return false;
    }

    private void releaseClaim(long id, String owner) {
        try {
            tx.executeWithoutResult(status -> outboxRepository.releaseClaim(id, owner));
        } catch (Exception releaseEx) {
            log.error("Failed to release outbox claim for feed_file id={}", id, releaseEx);
        }
    }

    private void recordOutboxWait(FeedFileOutboxRow row) {
        Instant staged = row.feedFileRecordedAt();
        if (staged == null) {
            return;
        }
        EtlMetrics.recordOutboxWait(meterRegistry, Duration.between(staged, Instant.now()));
    }

    /** E2E latency SLI: webhook accept → data available (successful load / duplicate skip). */
    private void recordPipelineE2e(FeedFileOutboxRow row) {
        Instant started = row.webhookRecordedAt();
        if (started == null) {
            return;
        }
        EtlMetrics.recordPipelineE2e(meterRegistry, Duration.between(started, Instant.now()));
    }

    private static String poisonErrorCode(Throwable root, Exception ex) {
        if (root instanceof PoisonFeedException poison) {
            return poison.getErrorCode().name();
        }
        if (ex instanceof PoisonFeedException poison) {
            return poison.getErrorCode().name();
        }
        return FeedFailureClassifier.errorCode(root != null ? root : ex).name();
    }

    private static void sleepQuietly(long millis) {
        if (millis <= 0L) {
            return;
        }
        try {
            Thread.sleep(millis);
        } catch (InterruptedException ie) {
            Thread.currentThread().interrupt();
        }
    }
}
