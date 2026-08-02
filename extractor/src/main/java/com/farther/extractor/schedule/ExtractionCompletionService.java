package com.farther.extractor.schedule;

import com.farther.extractor.claim.ClaimedWebhookEvent;
import com.farther.extractor.claim.WebhookEventClaimRepository;
import com.farther.extractor.coordinates.FeedFileRepository;
import com.farther.extractor.unzip.ExtractionResult;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class ExtractionCompletionService {

    private static final Logger log = LoggerFactory.getLogger(ExtractionCompletionService.class);

    private final FeedFileRepository feedFileRepository;
    private final WebhookEventClaimRepository claimRepository;

    public ExtractionCompletionService(
            FeedFileRepository feedFileRepository,
            WebhookEventClaimRepository claimRepository) {
        this.feedFileRepository = feedFileRepository;
        this.claimRepository = claimRepository;
    }

    @Transactional
    public void recordCoordinatesAndMarkProcessed(
            ClaimedWebhookEvent event, ExtractionResult result, String owner) {
        int inserted = feedFileRepository.saveAll(event.id(), event.eventId(), result.files());
        log.info(
                "Recorded feed_file coordinates webhook_event_id={} inserted={} total={}",
                event.id(),
                inserted,
                result.files().size());
        claimRepository.markProcessed(event.id(), owner);
    }
}
