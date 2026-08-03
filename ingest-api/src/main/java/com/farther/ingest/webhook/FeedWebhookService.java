package com.farther.ingest.webhook;

import com.farther.ingest.config.IngestProperties;
import com.farther.ingest.ops.WebhookEventRepository;
import io.github.resilience4j.retry.Retry;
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

    public FeedWebhookService(
            WebhookEventRepository webhookEventRepository,
            IngestProperties properties,
            @Qualifier("dbRetry") Retry dbRetry) {
        this.webhookEventRepository = webhookEventRepository;
        this.properties = properties;
        this.dbRetry = dbRetry;
    }

    public FeedArrivedResponse accept(FeedArrivedRequest request) {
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

    private static boolean isAbsolutePathConflict(DataIntegrityViolationException ex) {
        String message = String.valueOf(ex.getMostSpecificCause().getMessage());
        return message.contains("webhook_event_absolute_path_uq")
                || message.contains("(absolute_path)");
    }
}
