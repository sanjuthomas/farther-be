package com.farther.stager.schedule;

import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.coordinates.FeedFileRepository;
import com.farther.stager.unzip.StagedFile;
import com.farther.stager.unzip.StagingResult;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

class StagingCompletionServiceTest {

    private final FeedFileRepository feedFileRepository = Mockito.mock(FeedFileRepository.class);
    private final WebhookEventClaimRepository claimRepository =
            Mockito.mock(WebhookEventClaimRepository.class);
    private final StagingCompletionService service =
            new StagingCompletionService(feedFileRepository, claimRepository);

    @Test
    void recordsCoordinatesThenMarksProcessed() {
        ClaimedWebhookEvent event =
                new ClaimedWebhookEvent(
                        9L,
                        "evt-1",
                        Path.of("/farther-feed/landing/feed.zip"),
                        "abc",
                        "SHA-256",
                        "stager-1",
                        0,
                        java.time.Instant.parse("2026-08-01T17:40:00Z"));
        StagingResult result =
                new StagingResult(
                        Path.of("/farther-feed/staging/feed.zip"),
                        List.of(
                                new StagedFile(
                                        "feed.zip",
                                        "CLT-1.json",
                                        "CLT-1",
                                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(feedFileRepository.saveAll(9L, "evt-1", result.files())).thenReturn(1);

        service.recordCoordinatesAndMarkProcessed(event, result, "stager-1");

        verify(feedFileRepository).saveAll(9L, "evt-1", result.files());
        verify(claimRepository).markProcessed(9L, "stager-1");
    }
}
