package com.farther.stager.schedule;

import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import io.github.resilience4j.retry.Retry;
import java.util.List;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Returns stale {@code PROCESSING} webhook claims to {@code ACCEPTED}.
 *
 * <p>Crash or hung unzip can leave a row claimed forever (claim only selects {@code ACCEPTED}).
 * This sweeper runs on a separate scheduling thread (pool size ≥ 2) so it is not blocked by the
 * main poller's {@code synchronized} tick. A Postgres transaction advisory lock ensures only one
 * replica executes a sweep at a time.
 */
@Component
public class StaleClaimSweeper {

    private static final Logger log = LoggerFactory.getLogger(StaleClaimSweeper.class);

    private final Object sweeperLock = new Object();
    private final WebhookEventClaimRepository claimRepository;
    private final StagerProperties properties;
    private final Retry dbRetry;

    public StaleClaimSweeper(
            WebhookEventClaimRepository claimRepository,
            StagerProperties properties,
            @Qualifier("dbRetry") Retry dbRetry) {
        this.claimRepository = claimRepository;
        this.properties = properties;
        this.dbRetry = dbRetry;
    }

    @Scheduled(fixedDelayString = "${stager.stale-claim-sweep-ms:300000}")
    public List<Long> reclaimStaleClaims() {
        synchronized (sweeperLock) {
            long leaseSeconds = properties.claimLeaseSeconds();
            Optional<List<Long>> outcome =
                    dbRetry.executeSupplier(
                            () -> claimRepository.tryReclaimStaleProcessingClaims(leaseSeconds));
            if (outcome.isEmpty()) {
                log.debug("Skipping stale-claim sweep; another replica holds the advisory lock");
                return List.of();
            }
            List<Long> reclaimed = outcome.get();
            if (reclaimed.isEmpty()) {
                return List.of();
            }
            log.warn(
                    "Reclaimed {} stale PROCESSING webhook_event claim(s) older than {}s: ids={}",
                    reclaimed.size(),
                    leaseSeconds,
                    reclaimed);
            return reclaimed;
        }
    }
}
