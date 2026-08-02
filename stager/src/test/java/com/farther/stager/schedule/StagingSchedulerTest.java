package com.farther.stager.schedule;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import com.farther.stager.unzip.StagingResult;
import com.farther.stager.unzip.StagedFile;
import com.farther.stager.unzip.ZipUnpacker;
import java.nio.file.Path;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;

class StagingSchedulerTest {

    private final WebhookEventClaimRepository claimRepository = Mockito.mock(WebhookEventClaimRepository.class);
    private final StagingCompletionService completionService = Mockito.mock(StagingCompletionService.class);
    private final ZipUnpacker zipUnpacker = Mockito.mock(ZipUnpacker.class);
    private final StagerProperties properties =
            new StagerProperties("stager-1", Path.of("/farther-feed/staging"), 5000L);
    private final StagingScheduler scheduler =
            new StagingScheduler(claimRepository, completionService, zipUnpacker, properties);

    @BeforeEach
    void resetMocks() {
        Mockito.reset(claimRepository, completionService, zipUnpacker);
    }

    @Test
    void pollDoesNothingWhenNoAcceptedRows() throws Exception {
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.empty());

        scheduler.pollAndStage();

        verify(zipUnpacker, never()).unpack(any(), any());
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }

    @Test
    void pollExtractsRecordsCoordinatesAndMarksProcessed() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent claimed = new ClaimedWebhookEvent(9L, "evt-1", zip, "stager-1");
        StagingResult result = new StagingResult(
                Path.of("/farther-feed/staging/feed.zip"),
                List.of(new StagedFile(
                        "feed.zip",
                        "CLT-1.json",
                        "CLT-1",
                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(claimed));
        when(zipUnpacker.unpack(zip, properties.stagingDir())).thenReturn(result);

        scheduler.pollAndStage();

        verify(zipUnpacker).unpack(zip, properties.stagingDir());
        verify(completionService).recordCoordinatesAndMarkProcessed(claimed, result, "stager-1");
        verify(claimRepository, never()).releaseToAccepted(anyLong(), any());
    }

    @Test
    void pollReleasesClaimWhenExtractFails() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent claimed = new ClaimedWebhookEvent(9L, "evt-1", zip, "stager-1");
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(claimed));
        when(zipUnpacker.unpack(eq(zip), any())).thenThrow(new java.io.IOException("boom"));

        scheduler.pollAndStage();

        verify(claimRepository).releaseToAccepted(9L, "stager-1");
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }
}
