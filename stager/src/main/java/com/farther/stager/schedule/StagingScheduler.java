package com.farther.stager.schedule;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import com.farther.stager.unzip.StagingResult;
import com.farther.stager.unzip.ZipUnpacker;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
public class StagingScheduler {

    private static final Logger log = LoggerFactory.getLogger(StagingScheduler.class);

    private final Object schedulerLock = new Object();
    private final WebhookEventClaimRepository claimRepository;
    private final StagingCompletionService completionService;
    private final ZipUnpacker zipUnpacker;
    private final StagerProperties properties;

    public StagingScheduler(
            WebhookEventClaimRepository claimRepository,
            StagingCompletionService completionService,
            ZipUnpacker zipUnpacker,
            StagerProperties properties) {
        this.claimRepository = claimRepository;
        this.completionService = completionService;
        this.zipUnpacker = zipUnpacker;
        this.properties = properties;
    }

    @Scheduled(fixedDelayString = "${stager.fixed-delay-ms:2500}")
    public void pollAndStage() {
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
                StagingResult result = zipUnpacker.unpack(event.absolutePath(), properties.stagingDir());
                completionService.recordCoordinatesAndMarkProcessed(
                        event, result, properties.instanceId());
                log.info(
                        "Staged webhook_event id={} eventId={} files={} dir={}",
                        event.id(),
                        event.eventId(),
                        result.files().size(),
                        result.extractDir());
            } catch (Exception ex) {
                log.error(
                        "Staging failed for webhook_event id={} eventId={}; releasing to ACCEPTED",
                        event.id(),
                        event.eventId(),
                        ex);
                claimRepository.releaseToAccepted(event.id(), properties.instanceId());
            }
        }
    }
}
