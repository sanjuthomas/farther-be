package com.farther.ingest.webhook;

import com.farther.ingest.config.IngestProperties;
import com.farther.ingest.observability.IngestMetrics;
import com.farther.ingest.observability.PipelineMdc;
import com.farther.ingest.ops.WebhookEventRepository;
import io.github.resilience4j.retry.Retry;
import io.micrometer.core.instrument.MeterRegistry;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.stereotype.Service;

@Service
public class FeedWebhookService {

    private static final Logger log = LoggerFactory.getLogger(FeedWebhookService.class);

    private final WebhookEventRepository webhookEventRepository;
    private final IngestProperties properties;
    private final Retry dbRetry;
    private final MeterRegistry meterRegistry;

    public FeedWebhookService(
            WebhookEventRepository webhookEventRepository,
            IngestProperties properties,
            @Qualifier("dbRetry") Retry dbRetry,
            MeterRegistry meterRegistry) {
        this.webhookEventRepository = webhookEventRepository;
        this.properties = properties;
        this.dbRetry = dbRetry;
        this.meterRegistry = meterRegistry;
    }

    public FeedArrivedResponse accept(FeedArrivedRequest request) {
        long start = System.nanoTime();
        PipelineMdc.putEventId(request.eventId());
        try {
            FeedArrivedResponse response = acceptInternal(request);
            IngestMetrics.recordWebhook(meterRegistry, "accepted", "ok", System.nanoTime() - start);
            return response;
        } catch (FeedVerificationException ex) {
            IngestMetrics.recordWebhook(
                    meterRegistry, "rejected", rejectReason(ex), System.nanoTime() - start);
            throw ex;
        } catch (RuntimeException ex) {
            IngestMetrics.recordWebhook(
                    meterRegistry, "error", "unexpected", System.nanoTime() - start);
            throw ex;
        } finally {
            PipelineMdc.clear();
        }
    }

    private FeedArrivedResponse acceptInternal(FeedArrivedRequest request) {
        Path absolutePath;
        try {
            absolutePath =
                    LandingPathJail.resolveInside(
                            properties.landingDir(),
                            Path.of(request.feed().absolutePath()).normalize());
        } catch (IOException ex) {
            log.warn(
                    "Rejected feed webhook eventId={} reason=path_outside_landing absolutePath={} landingDir={}",
                    request.eventId(),
                    request.feed().absolutePath(),
                    properties.landingDir());
            throw new FeedPathNotAllowedException(
                    request.eventId(),
                    Path.of(request.feed().absolutePath()),
                    properties.landingDir());
        }

        if (!Files.isRegularFile(absolutePath)) {
            log.warn(
                    "Rejected feed webhook eventId={} reason=file_missing absolutePath={}",
                    request.eventId(),
                    absolutePath);
            throw new FeedFileNotFoundException(request.eventId(), absolutePath);
        }

        long sizeBytes;
        try {
            sizeBytes = Files.size(absolutePath);
        } catch (IOException ex) {
            throw new FeedFileReadException(request.eventId(), absolutePath, ex);
        }
        long maxZipBytes = properties.maxZipBytes();
        if (sizeBytes > maxZipBytes) {
            log.warn(
                    "Rejected feed webhook eventId={} reason=zip_too_large absolutePath={} sizeBytes={} maxBytes={}",
                    request.eventId(),
                    absolutePath,
                    sizeBytes,
                    maxZipBytes);
            throw new FeedZipTooLargeException(
                    request.eventId(), absolutePath, sizeBytes, maxZipBytes);
        }

        String computedChecksum;
        try {
            computedChecksum =
                    ChecksumCalculator.compute(absolutePath, request.feed().checksumAlgorithm());
        } catch (FeedFileReadException ex) {
            throw new FeedFileReadException(request.eventId(), absolutePath, ex.getCause());
        }

        String providedChecksum = request.feed().checksum();
        if (!computedChecksum.equalsIgnoreCase(providedChecksum)) {
            log.warn(
                    "Rejected feed webhook eventId={} reason=checksum_mismatch absolutePath={} algorithm={} provided={} computed={}",
                    request.eventId(),
                    absolutePath,
                    request.feed().checksumAlgorithm(),
                    providedChecksum,
                    computedChecksum);
            throw new ChecksumMismatchException(
                    request.eventId(), providedChecksum, computedChecksum);
        }

        try {
            dbRetry.executeRunnable(() -> webhookEventRepository.saveAccepted(request));
        } catch (DataIntegrityViolationException ex) {
            if (isAbsolutePathConflict(ex)) {
                log.warn(
                        "Rejected feed webhook eventId={} reason=duplicate_absolute_path absolutePath={}",
                        request.eventId(),
                        absolutePath);
                throw new DuplicateFeedPathException(request.eventId(), absolutePath);
            }
            if (isEventIdConflict(ex)) {
                return acceptDuplicateEventId(request, absolutePath, providedChecksum);
            }
            throw ex;
        }

        log.info(
                "Accepted feed webhook eventId={} eventType={} occurredAt={} source={} absolutePath={} checksumAlgorithm={} checksum={}",
                request.eventId(),
                request.eventType(),
                request.occurredAt(),
                request.source(),
                absolutePath,
                request.feed().checksumAlgorithm(),
                providedChecksum);
        return FeedArrivedResponse.accepted(request.eventId());
    }

    /**
     * At-least-once re-POST of the same event_id: return 202 when the stored path matches. Reusing
     * an event_id with a different absolute_path is rejected.
     */
    private FeedArrivedResponse acceptDuplicateEventId(
            FeedArrivedRequest request, Path absolutePath, String providedChecksum) {
        String registeredPath =
                webhookEventRepository.findAbsolutePathByEventId(request.eventId()).orElse(null);
        String requestedPath = request.feed().absolutePath();
        if (registeredPath != null && registeredPath.equals(requestedPath)) {
            log.info(
                    "Idempotent accept duplicate event_id={} absolutePath={} checksumAlgorithm={} checksum={}",
                    request.eventId(),
                    absolutePath,
                    request.feed().checksumAlgorithm(),
                    providedChecksum);
            return FeedArrivedResponse.accepted(request.eventId());
        }
        log.warn(
                "Rejected feed webhook eventId={} reason=duplicate_event_id_path_mismatch "
                        + "requestedPath={} registeredPath={}",
                request.eventId(),
                requestedPath,
                registeredPath);
        throw new DuplicateEventIdException(request.eventId(), requestedPath);
    }

    private static String rejectReason(FeedVerificationException ex) {
        if (ex instanceof FeedPathNotAllowedException) {
            return "path_outside_landing";
        }
        if (ex instanceof FeedFileNotFoundException) {
            return "file_missing";
        }
        if (ex instanceof FeedZipTooLargeException) {
            return "zip_too_large";
        }
        if (ex instanceof ChecksumMismatchException) {
            return "checksum_mismatch";
        }
        if (ex instanceof DuplicateFeedPathException) {
            return "duplicate_absolute_path";
        }
        if (ex instanceof DuplicateEventIdException) {
            return "duplicate_event_id_path_mismatch";
        }
        if (ex instanceof FeedFileReadException) {
            return "file_read";
        }
        return "verification";
    }

    private static boolean isAbsolutePathConflict(DataIntegrityViolationException ex) {
        String message = String.valueOf(ex.getMostSpecificCause().getMessage());
        return message.contains("webhook_event_absolute_path_uq")
                || message.contains("(absolute_path)=");
    }

    private static boolean isEventIdConflict(DataIntegrityViolationException ex) {
        String message = String.valueOf(ex.getMostSpecificCause().getMessage());
        return message.contains("webhook_event_event_id_uq") || message.contains("(event_id)=");
    }
}
