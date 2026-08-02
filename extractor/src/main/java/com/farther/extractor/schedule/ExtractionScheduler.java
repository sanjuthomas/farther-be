package com.farther.extractor.schedule;

import com.farther.extractor.claim.ClaimedWebhookEvent;
import com.farther.extractor.claim.WebhookEventClaimRepository;
import com.farther.extractor.config.ExtractorProperties;
import com.farther.extractor.unzip.ExtractionResult;
import com.farther.extractor.unzip.ZipExtractor;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class ExtractionScheduler {

    private static final Logger log = LoggerFactory.getLogger(ExtractionScheduler.class);

    private final Object schedulerLock = new Object();
    private final WebhookEventClaimRepository claimRepository;
    private final ExtractionCompletionService completionService;
    private final ZipExtractor zipExtractor;
    private final ExtractorProperties properties;

    public ExtractionScheduler(
            WebhookEventClaimRepository claimRepository,
            ExtractionCompletionService completionService,
            ZipExtractor zipExtractor,
            ExtractorProperties properties) {
        this.claimRepository = claimRepository;
        this.completionService = completionService;
        this.zipExtractor = zipExtractor;
        this.properties = properties;
    }

    @Scheduled(fixedDelayString = "${extractor.fixed-delay-ms:5000}")
    public void pollAndExtract() {
        synchronized (schedulerLock) {
            Optional<ClaimedWebhookEvent> claimed =
                    claimRepository.claimNextAccepted(properties.instanceId());
            if (claimed.isEmpty()) {
                return;
            }

            ClaimedWebhookEvent event = claimed.get();
            log.info(
                    "Claimed webhook_event id={} eventId={} owner={} zip={}",
                    event.id(),
                    event.eventId(),
                    event.owner(),
                    event.absolutePath());

            try {
                ExtractionResult result = zipExtractor.extract(event.absolutePath(), properties.stagingDir());
                completionService.recordCoordinatesAndMarkProcessed(
                        event, result, properties.instanceId());
                log.info(
                        "Extracted webhook_event id={} eventId={} files={} dir={}",
                        event.id(),
                        event.eventId(),
                        result.files().size(),
                        result.extractDir());
            } catch (Exception ex) {
                log.error(
                        "Extraction failed for webhook_event id={} eventId={}; releasing to ACCEPTED",
                        event.id(),
                        event.eventId(),
                        ex);
                claimRepository.releaseToAccepted(event.id(), properties.instanceId());
            }
        }
    }
}
