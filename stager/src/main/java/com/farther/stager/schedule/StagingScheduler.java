package com.farther.stager.schedule;

import com.farther.stager.checksum.ZipChecksumVerifier;
import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import com.farther.stager.dlq.StagingFailureRecorder;
import com.farther.stager.observability.PipelineMdc;
import com.farther.stager.observability.StagerMetrics;
import com.farther.stager.path.LandingPathJail;
import com.farther.stager.unzip.StagingResult;
import com.farther.stager.unzip.ZipUnpacker;
import io.github.resilience4j.retry.Retry;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.nio.file.Path;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class StagingScheduler {

    private static final Logger log = LoggerFactory.getLogger(StagingScheduler.class);

    private final Object schedulerLock = new Object();
    private final WebhookEventClaimRepository claimRepository;
    private final StagingCompletionService completionService;
    private final StagingFailureRecorder stagingFailureRecorder;
    private final ZipUnpacker zipUnpacker;
    private final ZipChecksumVerifier checksumVerifier;
    private final StagerProperties properties;
    private final Retry dbRetry;
    private final MeterRegistry meterRegistry;

    public StagingScheduler(
            WebhookEventClaimRepository claimRepository,
            StagingCompletionService completionService,
            StagingFailureRecorder stagingFailureRecorder,
            ZipUnpacker zipUnpacker,
            ZipChecksumVerifier checksumVerifier,
            StagerProperties properties,
            @Qualifier("dbRetry") Retry dbRetry,
            MeterRegistry meterRegistry) {
        this.claimRepository = claimRepository;
        this.completionService = completionService;
        this.stagingFailureRecorder = stagingFailureRecorder;
        this.zipUnpacker = zipUnpacker;
        this.checksumVerifier = checksumVerifier;
        this.properties = properties;
        this.dbRetry = dbRetry;
        this.meterRegistry = meterRegistry;
    }

    @Scheduled(fixedDelayString = "${stager.fixed-delay-ms:2500}")
    public void pollAndStage() {
        synchronized (schedulerLock) {
            Optional<ClaimedWebhookEvent> claimed =
                    dbRetry.executeSupplier(
                            () -> claimRepository.claimNextAccepted(properties.instanceId()));
            if (claimed.isEmpty()) {
                return;
            }

            ClaimedWebhookEvent event = claimed.get();
            PipelineMdc.putWebhook(event.id(), event.eventId());
            try {
                if (event.recordedAt() != null) {
                    StagerMetrics.recordClaim(
                            meterRegistry,
                            java.time.Duration.between(
                                    event.recordedAt(), java.time.Instant.now()));
                }
                stageClaimed(event);
            } finally {
                PipelineMdc.clear();
            }
        }
    }

    private void stageClaimed(ClaimedWebhookEvent event) {
        long start = System.nanoTime();
        log.info(
                "Claimed webhook_event id={} eventId={} owner={} zip={} priorAttempts={}",
                event.id(),
                event.eventId(),
                event.owner(),
                event.absolutePath(),
                event.attemptCount());

        Path zipPath;
        try {
            zipPath = LandingPathJail.resolveInside(properties.landingDir(), event.absolutePath());
            checksumVerifier.verify(zipPath, event.checksum(), event.checksumAlgorithm());
        } catch (IOException ex) {
            handleUnzipFailure(event, ex, start);
            return;
        }

        StagingResult result;
        try {
            result = zipUnpacker.unpack(zipPath, properties.stagingDir());
        } catch (IOException ex) {
            handleUnzipFailure(event, ex, start);
            return;
        }

        try {
            dbRetry.executeRunnable(
                    () ->
                            completionService.recordCoordinatesAndMarkProcessed(
                                    event, result, properties.instanceId()));
            StagerMetrics.recordProcess(meterRegistry, "staged", System.nanoTime() - start);
            log.info(
                    "Staged webhook_event id={} eventId={} files={} dir={}",
                    event.id(),
                    event.eventId(),
                    result.files().size(),
                    result.extractDir());
        } catch (Exception ex) {
            StagerMetrics.recordProcess(
                    meterRegistry, "db_completion_release", System.nanoTime() - start);
            log.error(
                    "DB completion failed after retries for webhook_event id={} eventId={}; "
                            + "releasing to ACCEPTED for another claim (unzip will replace)",
                    event.id(),
                    event.eventId(),
                    ex);
            dbRetry.executeRunnable(
                    () ->
                            claimRepository.releaseToAccepted(
                                    event.id(),
                                    properties.instanceId(),
                                    "DB completion failed after retries: " + rootMessage(ex)));
        }
    }

    private void handleUnzipFailure(ClaimedWebhookEvent event, IOException ex, long startNanos) {
        String message = rootMessage(ex);
        int attempts =
                dbRetry.executeSupplier(
                        () ->
                                claimRepository.incrementUnzipAttempt(
                                        event.id(), properties.instanceId(), message));
        if (attempts <= 0) {
            StagerMetrics.recordProcess(
                    meterRegistry, "unzip_retry", System.nanoTime() - startNanos);
            log.error(
                    "Unzip failed but could not increment attempt_count for webhook_event id={} eventId={}",
                    event.id(),
                    event.eventId(),
                    ex);
            dbRetry.executeRunnable(
                    () ->
                            claimRepository.releaseToAccepted(
                                    event.id(), properties.instanceId(), message));
            return;
        }

        if (attempts >= properties.maxUnzipAttempts()) {
            StagerMetrics.recordProcess(
                    meterRegistry, "staging_failed", System.nanoTime() - startNanos);
            log.error(
                    "Unzip failed permanently for webhook_event id={} eventId={} attempts={}/{}; "
                            + "recording STAGING_FAILED DLQ and marking FAILED "
                            + "(ops may reset to ACCEPTED, or vendor may send a new file)",
                    event.id(),
                    event.eventId(),
                    attempts,
                    properties.maxUnzipAttempts(),
                    ex);
            dbRetry.executeRunnable(
                    () ->
                            stagingFailureRecorder.recordAndMarkFailed(
                                    event, properties.instanceId(), message, attempts));
            return;
        }

        StagerMetrics.recordProcess(meterRegistry, "unzip_retry", System.nanoTime() - startNanos);
        log.warn(
                "Unzip failed for webhook_event id={} eventId={} attempts={}/{}; releasing to ACCEPTED",
                event.id(),
                event.eventId(),
                attempts,
                properties.maxUnzipAttempts(),
                ex);
        dbRetry.executeRunnable(
                () ->
                        claimRepository.releaseToAccepted(
                                event.id(), properties.instanceId(), message));
    }

    private static String rootMessage(Throwable ex) {
        Throwable current = ex;
        while (current.getCause() != null && current.getCause() != current) {
            current = current.getCause();
        }
        String message = current.getMessage();
        if (message == null || message.isBlank()) {
            return current.getClass().getSimpleName();
        }
        return message;
    }
}
