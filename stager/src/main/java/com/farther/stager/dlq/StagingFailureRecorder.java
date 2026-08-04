package com.farther.stager.dlq;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Durable terminal staging failure: {@code ops.feed_dlq} ({@code STAGING_FAILED}) + webhook {@code
 * FAILED} in one TX so ops can reset the webhook to {@code ACCEPTED} from the DLQ UI.
 */
@Service
public class StagingFailureRecorder {

    private static final Logger log = LoggerFactory.getLogger(StagingFailureRecorder.class);

    private final FeedDlqRepository feedDlqRepository;
    private final WebhookEventClaimRepository claimRepository;

    public StagingFailureRecorder(
            FeedDlqRepository feedDlqRepository, WebhookEventClaimRepository claimRepository) {
        this.feedDlqRepository = feedDlqRepository;
        this.claimRepository = claimRepository;
    }

    @Transactional
    public void recordAndMarkFailed(
            ClaimedWebhookEvent event, String owner, String detail, int attemptCount) {
        String absolutePath = event.absolutePath().toString();
        String zipFileName = event.absolutePath().getFileName().toString();
        feedDlqRepository.insertStagingFailed(
                event.eventId(), event.id(), zipFileName, absolutePath, detail, attemptCount);
        claimRepository.markFailed(event.id(), owner, detail);
        log.error(
                "Recorded STAGING_FAILED DLQ and marked webhook_event id={} eventId={} FAILED attempts={}",
                event.id(),
                event.eventId(),
                attemptCount);
    }
}
