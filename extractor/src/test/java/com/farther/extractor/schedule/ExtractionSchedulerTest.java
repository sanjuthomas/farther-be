package com.farther.extractor.schedule;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.extractor.claim.ClaimedWebhookEvent;
import com.farther.extractor.claim.WebhookEventClaimRepository;
import com.farther.extractor.config.ExtractorProperties;
import com.farther.extractor.unzip.ExtractionResult;
import com.farther.extractor.unzip.ExtractedFile;
import com.farther.extractor.unzip.ZipExtractor;
import java.nio.file.Path;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

class ExtractionSchedulerTest {

    private final WebhookEventClaimRepository claimRepository = Mockito.mock(WebhookEventClaimRepository.class);
    private final ExtractionCompletionService completionService = Mockito.mock(ExtractionCompletionService.class);
    private final ZipExtractor zipExtractor = Mockito.mock(ZipExtractor.class);
    private final ExtractorProperties properties =
            new ExtractorProperties("extractor-1", Path.of("/farther-feed/staging"), 5000L);
    private final ExtractionScheduler scheduler =
            new ExtractionScheduler(claimRepository, completionService, zipExtractor, properties);

    @BeforeEach
    void resetMocks() {
        Mockito.reset(claimRepository, completionService, zipExtractor);
    }

    @Test
    void pollDoesNothingWhenNoAcceptedRows() throws Exception {
        when(claimRepository.claimNextAccepted("extractor-1")).thenReturn(Optional.empty());

        scheduler.pollAndExtract();

        verify(zipExtractor, never()).extract(any(), any());
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }

    @Test
    void pollExtractsRecordsCoordinatesAndMarksProcessed() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent claimed = new ClaimedWebhookEvent(9L, "evt-1", zip, "extractor-1");
        ExtractionResult result = new ExtractionResult(
                Path.of("/farther-feed/staging/feed.zip"),
                List.of(new ExtractedFile(
                        "feed.zip",
                        "CLT-1.json",
                        "CLT-1",
                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(claimRepository.claimNextAccepted("extractor-1")).thenReturn(Optional.of(claimed));
        when(zipExtractor.extract(zip, properties.stagingDir())).thenReturn(result);

        scheduler.pollAndExtract();

        verify(zipExtractor).extract(zip, properties.stagingDir());
        verify(completionService).recordCoordinatesAndMarkProcessed(claimed, result, "extractor-1");
        verify(claimRepository, never()).releaseToAccepted(anyLong(), any());
    }

    @Test
    void pollReleasesClaimWhenExtractFails() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent claimed = new ClaimedWebhookEvent(9L, "evt-1", zip, "extractor-1");
        when(claimRepository.claimNextAccepted("extractor-1")).thenReturn(Optional.of(claimed));
        when(zipExtractor.extract(eq(zip), any())).thenThrow(new java.io.IOException("boom"));

        scheduler.pollAndExtract();

        verify(claimRepository).releaseToAccepted(9L, "extractor-1");
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }
}
