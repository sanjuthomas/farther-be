package com.farther.stager.dlq;

import static org.mockito.Mockito.verify;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

class StagingFailureRecorderTest {

    @Test
    void recordAndMarkFailedInsertsDlqThenMarksWebhookFailed() {
        FeedDlqRepository feedDlqRepository = Mockito.mock(FeedDlqRepository.class);
        WebhookEventClaimRepository claimRepository =
                Mockito.mock(WebhookEventClaimRepository.class);
        StagingFailureRecorder recorder =
                new StagingFailureRecorder(feedDlqRepository, claimRepository);
        ClaimedWebhookEvent event =
                new ClaimedWebhookEvent(
                        9L,
                        "evt-1",
                        Path.of("/farther-feed/landing/feed.zip"),
                        "deadbeef",
                        "SHA-256",
                        "stager-1",
                        2,
                        java.time.Instant.parse("2026-08-01T17:40:00Z"));

        recorder.recordAndMarkFailed(event, "stager-1", "corrupt", 3);

        verify(feedDlqRepository)
                .insertStagingFailed(
                        "evt-1", 9L, "feed.zip", "/farther-feed/landing/feed.zip", "corrupt", 3);
        verify(claimRepository).markFailed(9L, "stager-1", "corrupt");
    }
}
