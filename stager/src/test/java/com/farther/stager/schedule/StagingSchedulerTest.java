package com.farther.stager.schedule;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.checksum.ZipChecksumVerifier;
import com.farther.stager.claim.ClaimedWebhookEvent;
import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import com.farther.stager.dlq.StagingFailureRecorder;
import com.farther.stager.unzip.StagedFile;
import com.farther.stager.unzip.StagingResult;
import com.farther.stager.unzip.ZipUnpacker;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.io.IOException;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.EmptyResultDataAccessException;

class StagingSchedulerTest {

    private final WebhookEventClaimRepository claimRepository =
            Mockito.mock(WebhookEventClaimRepository.class);
    private final StagingCompletionService completionService =
            Mockito.mock(StagingCompletionService.class);
    private final StagingFailureRecorder stagingFailureRecorder =
            Mockito.mock(StagingFailureRecorder.class);
    private final ZipUnpacker zipUnpacker = Mockito.mock(ZipUnpacker.class);
    private final ZipChecksumVerifier checksumVerifier = Mockito.mock(ZipChecksumVerifier.class);
    private final StagerProperties properties =
            new StagerProperties(
                    "stager-1",
                    Path.of("/farther-feed/landing"),
                    Path.of("/farther-feed/staging"),
                    5000L,
                    3,
                    60_000L,
                    15_000L,
                    new StagerProperties.DbRetry(3, 1L, 2.0, 0.0));
    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private final Retry retry =
            Retry.of(
                    "dbRetry",
                    RetryConfig.custom()
                            .maxAttempts(3)
                            .intervalFunction(
                                    IntervalFunction.ofExponentialBackoff(
                                            Duration.ofMillis(1), 1.0))
                            .retryExceptions(DataAccessResourceFailureException.class)
                            .ignoreExceptions(
                                    DataIntegrityViolationException.class,
                                    EmptyResultDataAccessException.class)
                            .build());
    private final StagingScheduler scheduler =
            new StagingScheduler(
                    claimRepository,
                    completionService,
                    stagingFailureRecorder,
                    zipUnpacker,
                    checksumVerifier,
                    properties,
                    retry,
                    meterRegistry);

    @BeforeEach
    void resetMocks() {
        Mockito.reset(
                claimRepository,
                completionService,
                stagingFailureRecorder,
                zipUnpacker,
                checksumVerifier);
        meterRegistry.clear();
    }

    private static ClaimedWebhookEvent claimed(Path zip, int attempts) {
        return new ClaimedWebhookEvent(
                9L,
                "evt-1",
                zip,
                "deadbeef",
                "SHA-256",
                "stager-1",
                attempts,
                java.time.Instant.parse("2026-08-01T17:40:00Z"));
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
        ClaimedWebhookEvent event = claimed(zip, 0);
        StagingResult result =
                new StagingResult(
                        Path.of("/farther-feed/staging/feed.zip"),
                        List.of(
                                new StagedFile(
                                        "feed.zip",
                                        "CLT-1.json",
                                        "CLT-1",
                                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        when(zipUnpacker.unpack(zip, properties.stagingDir())).thenReturn(result);

        scheduler.pollAndStage();

        verify(checksumVerifier).verify(zip, "deadbeef", "SHA-256");
        verify(zipUnpacker).unpack(zip, properties.stagingDir());
        verify(completionService).recordCoordinatesAndMarkProcessed(event, result, "stager-1");
        verify(claimRepository, never()).releaseToAccepted(anyLong(), any(), any());
        verify(stagingFailureRecorder, never()).recordAndMarkFailed(any(), any(), any(), anyInt());
    }

    @Test
    void pollReleasesClaimWhenChecksumFailsBeforeMaxAttempts() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent event = claimed(zip, 0);
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        doThrow(new IOException("Checksum mismatch"))
                .when(checksumVerifier)
                .verify(any(), any(), any());
        when(claimRepository.incrementUnzipAttempt(9L, "stager-1", "Checksum mismatch"))
                .thenReturn(1);

        scheduler.pollAndStage();

        verify(zipUnpacker, never()).unpack(any(), any());
        verify(claimRepository).incrementUnzipAttempt(9L, "stager-1", "Checksum mismatch");
        verify(claimRepository).releaseToAccepted(9L, "stager-1", "Checksum mismatch");
        verify(stagingFailureRecorder, never()).recordAndMarkFailed(any(), any(), any(), anyInt());
    }

    @Test
    void pollReleasesClaimWhenUnzipFailsBeforeMaxAttempts() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent event = claimed(zip, 0);
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        when(zipUnpacker.unpack(eq(zip), any())).thenThrow(new IOException("boom"));
        when(claimRepository.incrementUnzipAttempt(9L, "stager-1", "boom")).thenReturn(1);

        scheduler.pollAndStage();

        verify(claimRepository).incrementUnzipAttempt(9L, "stager-1", "boom");
        verify(claimRepository).releaseToAccepted(9L, "stager-1", "boom");
        verify(stagingFailureRecorder, never()).recordAndMarkFailed(any(), any(), any(), anyInt());
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }

    @Test
    void pollRecordsDlqAndMarksFailedWhenUnzipFailsAtMaxAttempts() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent event = claimed(zip, 2);
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        when(zipUnpacker.unpack(eq(zip), any())).thenThrow(new IOException("corrupt"));
        when(claimRepository.incrementUnzipAttempt(9L, "stager-1", "corrupt")).thenReturn(3);

        scheduler.pollAndStage();

        verify(stagingFailureRecorder).recordAndMarkFailed(event, "stager-1", "corrupt", 3);
        verify(claimRepository, never()).markFailed(anyLong(), any(), any());
        verify(claimRepository, never()).releaseToAccepted(anyLong(), any(), any());
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }

    @Test
    void pollReleasesClaimWhenIncrementUnzipAttemptReturnsZero() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent event = claimed(zip, 0);
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        when(zipUnpacker.unpack(eq(zip), any()))
                .thenThrow(new IOException("boom", new IllegalStateException("root-cause")));
        when(claimRepository.incrementUnzipAttempt(9L, "stager-1", "root-cause")).thenReturn(0);

        scheduler.pollAndStage();

        verify(claimRepository).incrementUnzipAttempt(9L, "stager-1", "root-cause");
        verify(claimRepository).releaseToAccepted(9L, "stager-1", "root-cause");
        verify(stagingFailureRecorder, never()).recordAndMarkFailed(any(), any(), any(), anyInt());
        verify(completionService, never()).recordCoordinatesAndMarkProcessed(any(), any(), any());
    }

    @Test
    void pollRetriesDbCompletionThenReleasesWithoutBurningUnzipAttempts() throws Exception {
        Path zip = Path.of("/farther-feed/landing/feed.zip");
        ClaimedWebhookEvent event = claimed(zip, 0);
        StagingResult result =
                new StagingResult(
                        Path.of("/farther-feed/staging/feed.zip"),
                        List.of(
                                new StagedFile(
                                        "feed.zip",
                                        "CLT-1.json",
                                        "CLT-1",
                                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"))));
        when(claimRepository.claimNextAccepted("stager-1")).thenReturn(Optional.of(event));
        when(zipUnpacker.unpack(zip, properties.stagingDir())).thenReturn(result);
        Mockito.doThrow(new DataAccessResourceFailureException("db down"))
                .when(completionService)
                .recordCoordinatesAndMarkProcessed(event, result, "stager-1");

        scheduler.pollAndStage();

        verify(completionService, times(3))
                .recordCoordinatesAndMarkProcessed(event, result, "stager-1");
        verify(claimRepository, never()).incrementUnzipAttempt(anyLong(), any(), any());
        verify(claimRepository)
                .releaseToAccepted(
                        eq(9L), eq("stager-1"), org.mockito.ArgumentMatchers.contains("db down"));
        verify(stagingFailureRecorder, never()).recordAndMarkFailed(any(), any(), any(), anyInt());
        verify(claimRepository, never()).releaseToAccepted(anyLong(), any(), isNull());
    }
}
