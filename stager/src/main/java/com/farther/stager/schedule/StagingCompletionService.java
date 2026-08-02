package com.farther.stager.schedule;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.coordinates.FeedFileRepository;
import com.farther.stager.unzip.StagingResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class StagingCompletionService {

    private static final Logger log = LoggerFactory.getLogger(StagingCompletionService.class);

    private final FeedFileRepository feedFileRepository;
    private final WebhookEventClaimRepository claimRepository;

    public StagingCompletionService(
            FeedFileRepository feedFileRepository,
            WebhookEventClaimRepository claimRepository) {
        this.feedFileRepository = feedFileRepository;
        this.claimRepository = claimRepository;
    }

    @Transactional
    public void recordCoordinatesAndMarkProcessed(
            ClaimedWebhookEvent event, StagingResult result, String owner) {
        int inserted = feedFileRepository.saveAll(event.id(), event.eventId(), result.files());
        log.info(
                "Recorded feed_file coordinates webhook_event_id={} inserted={} total={}",
                event.id(),
                inserted,
                result.files().size());
        claimRepository.markProcessed(event.id(), owner);
    }
}
