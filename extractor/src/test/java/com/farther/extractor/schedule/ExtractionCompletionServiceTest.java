package com.farther.extractor.schedule;

import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.extractor.claim.ClaimedWebhookEvent;
import com.farther.extractor.claim.WebhookEventClaimRepository;
import com.farther.extractor.coordinates.FeedFileRepository;
import com.farther.extractor.unzip.ExtractionResult;
import com.farther.extractor.unzip.ExtractedFile;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

class ExtractionCompletionServiceTest {

    private final FeedFileRepository feedFileRepository = Mockito.mock(FeedFileRepository.class);
    private final WebhookEventClaimRepository claimRepository = Mockito.mock(WebhookEventClaimRepository.class);
    private final ExtractionCompletionService service =
            new ExtractionCompletionService(feedFileRepository, claimRepository);

    @Test
    void recordsCoordinatesThenMarksProcessed() {
        ClaimedWebhookEvent event =
                new ClaimedWebhookEvent(9L, "evt-1", Path.of("/farther-feed/landing/feed.zip"), "extractor-1");
        ExtractionResult result = new ExtractionResult(
                Path.of("/farther-feed/staging/feed.zip"),
                List.of(new ExtractedFile(
                        "feed.zip",
                        "CLT-1.json",
                        "CLT-1",
                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(feedFileRepository.saveAll(9L, "evt-1", result.files())).thenReturn(1);

        service.recordCoordinatesAndMarkProcessed(event, result, "extractor-1");

        verify(feedFileRepository).saveAll(9L, "evt-1", result.files());
        verify(claimRepository).markProcessed(9L, "extractor-1");
    }
}
