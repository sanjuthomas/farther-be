package com.farther.etl.outbox;

import com.farther.etl.config.EtlProperties;
import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.FeedFailureClassifier;
import com.farther.etl.feed.FeedFileMessage;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.DuplicatePayloadException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.retry.Retry;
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

    public FeedFileOutboxPoller(
            FeedFileOutboxRepository outboxRepository,
            PortfolioLoadService portfolioLoadService,
            FeedDlqService feedDlqService,
            EtlProperties properties,
            @Qualifier("dbRetry") Retry dbRetry,
            PlatformTransactionManager transactionManager) {
        this.outboxRepository = outboxRepository;
        this.portfolioLoadService = portfolioLoadService;
        this.feedDlqService = feedDlqService;
        this.properties = properties;
        this.dbRetry = dbRetry;
        this.tx = new TransactionTemplate(transactionManager);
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
        Boolean stillOwned =
                tx.execute(status -> outboxRepository.heartbeat(row.id(), owner));
        if (!Boolean.TRUE.equals(stillOwned)) {
            log.info(
                    "Skipping feed_file id={} — claim lost or already processed", row.id());
            return false;
        }

        FeedFileMessage message = row.toMessage();
        int unknownMax = Math.max(1, properties.getUnknownRetry().getMaxAttempts());
        long unknownIntervalMs = Math.max(0L, properties.getUnknownRetry().getInitialIntervalMs());

        for (int attempt = 1; attempt <= unknownMax; attempt++) {
            final int attemptNumber = attempt;
            try {
                dbRetry.executeCheckedSupplier(
                        () -> {
                            tx.executeWithoutResult(
                                    status -> {
                                        try {
                                            portfolioLoadService.loadFeedFile(message);
                                        } catch (RuntimeException runtime) {
                                            throw runtime;
                                        } catch (Exception checked) {
                                            throw new IllegalStateException(checked);
                                        }
                                        outboxRepository.markProcessed(row.id(), owner);
                                    });
                            return null;
                        });
                return true;
            } catch (DuplicatePayloadException ex) {
                log.info(
                        "Duplicate payload for feed_file id={} checksum={}; marking processed",
                        row.id(),
                        ex.getChecksum());
                tx.executeWithoutResult(
                        status -> outboxRepository.markProcessed(row.id(), owner));
                return true;
            } catch (ConcurrentVersionException ex) {
                return handleTransient(row, owner, message, ex);
            } catch (Exception ex) {
                Throwable root = FeedFailureClassifier.root(ex);
                if (FeedFailureClassifier.isDuplicatePayload(root)
                        || FeedFailureClassifier.isDuplicatePayload(ex)) {
                    String checksum =
                            root instanceof DuplicatePayloadException dup
                                    ? dup.getChecksum()
                                    : "unknown";
                    log.info(
                            "Duplicate payload for feed_file id={} checksum={}; marking processed",
                            row.id(),
                            checksum);
                    tx.executeWithoutResult(
                            status -> outboxRepository.markProcessed(row.id(), owner));
                    return true;
                }
                if (FeedFailureClassifier.isPoison(root) || FeedFailureClassifier.isPoison(ex)) {
                    tx.executeWithoutResult(
                            status -> {
                                feedDlqService.recordPoison(
                                        message,
                                        root instanceof Exception ? root : ex,
                                        attemptNumber);
                                outboxRepository.markProcessed(row.id(), owner);
                            });
                    return true;
                }
                if (FeedFailureClassifier.isTransient(root)
                        || FeedFailureClassifier.isTransient(ex)) {
                    return handleTransient(row, owner, message, ex);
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
                                outboxRepository.markProcessed(row.id(), owner);
                            });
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
            FeedFileOutboxRow row, String owner, FeedFileMessage message, Exception ex) {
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
                                outboxRepository.markProcessed(row.id(), owner);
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
        return Boolean.TRUE.equals(exhausted);
    }

    private void releaseClaim(long id, String owner) {
        try {
            tx.executeWithoutResult(status -> outboxRepository.releaseClaim(id, owner));
        } catch (Exception releaseEx) {
            log.error("Failed to release outbox claim for feed_file id={}", id, releaseEx);
        }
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
