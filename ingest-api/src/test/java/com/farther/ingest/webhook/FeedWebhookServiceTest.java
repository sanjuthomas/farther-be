package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.farther.ingest.ops.WebhookEventRepository;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Optional;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mockito;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.EmptyResultDataAccessException;

class FeedWebhookServiceTest {

    private final WebhookEventRepository webhookEventRepository =
            Mockito.mock(WebhookEventRepository.class);
    private final Retry dbRetry =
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
    private final SimpleMeterRegistry meterRegistry = new SimpleMeterRegistry();
    private FeedWebhookService service;

    @TempDir Path tempDir;

    @BeforeEach
    void resetMocks() {
        Mockito.reset(webhookEventRepository);
        meterRegistry.clear();
        service =
                new FeedWebhookService(
                        webhookEventRepository,
                        new com.farther.ingest.config.IngestProperties(
                                tempDir,
                                1_048_576L,
                                new com.farther.ingest.config.IngestProperties.DbRetry(
                                        3, 1L, 2.0, 0.0)),
                        dbRetry,
                        meterRegistry);
    }

    @Test
    void acceptPersistsThenReturnsAcceptedWhenChecksumMatches() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174000Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");

        FeedArrivedResponse response = service.accept(request);

        assertThat(response.eventId()).isEqualTo("evt-1");
        assertThat(response.status()).isEqualTo("accepted");
        assertThat(response.message()).isNull();
        verify(webhookEventRepository).saveAccepted(request);
        assertThat(meterRegistry.find("farther.ingest.webhook").tag("outcome", "accepted").timer())
                .isNotNull();
        assertThat(
                        meterRegistry
                                .find("farther.ingest.webhook")
                                .tag("outcome", "accepted")
                                .timer()
                                .count())
                .isEqualTo(1);
    }

    @Test
    void acceptDoesNotPersistWhenPathOutsideLanding() throws Exception {
        Path outside = Files.createTempFile("outside-landing-", ".zip");
        try {
            Files.writeString(outside, "portfolio-bytes");
            String checksum = sha256(Files.readAllBytes(outside));

            assertThatThrownBy(
                            () -> service.accept(request(outside.toString(), checksum, "SHA-256")))
                    .isInstanceOf(FeedPathNotAllowedException.class)
                    .hasMessageContaining("landing root");

            verifyNoInteractions(webhookEventRepository);
        } finally {
            Files.deleteIfExists(outside);
        }
    }

    @Test
    void acceptDoesNotPersistWhenChecksumMismatches() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174001Z.zip");
        Files.writeString(zip, "portfolio-bytes");

        assertThatThrownBy(() -> service.accept(request(zip.toString(), "deadbeef", "SHA-256")))
                .isInstanceOf(ChecksumMismatchException.class)
                .hasMessageContaining("Checksum mismatch");

        verifyNoInteractions(webhookEventRepository);
    }

    @Test
    void acceptDoesNotPersistWhenZipExceedsMaxBytes() throws Exception {
        service =
                new FeedWebhookService(
                        webhookEventRepository,
                        new com.farther.ingest.config.IngestProperties(
                                tempDir,
                                8L,
                                new com.farther.ingest.config.IngestProperties.DbRetry(
                                        3, 1L, 2.0, 0.0)),
                        dbRetry,
                        meterRegistry);
        Path zip = tempDir.resolve("client-portfolio-20260801T174008Z.zip");
        Files.writeString(zip, "twelve-bytes"); // 12 > 8
        String checksum = sha256(Files.readAllBytes(zip));

        assertThatThrownBy(() -> service.accept(request(zip.toString(), checksum, "SHA-256")))
                .isInstanceOf(FeedZipTooLargeException.class)
                .hasMessageContaining("Feed zip too large")
                .hasMessageContaining("sizeBytes=12")
                .hasMessageContaining("maxBytes=8");

        verifyNoInteractions(webhookEventRepository);
    }

    @Test
    void acceptAllowsZipAtExactMaxBytes() throws Exception {
        service =
                new FeedWebhookService(
                        webhookEventRepository,
                        new com.farther.ingest.config.IngestProperties(
                                tempDir,
                                12L,
                                new com.farther.ingest.config.IngestProperties.DbRetry(
                                        3, 1L, 2.0, 0.0)),
                        dbRetry,
                        meterRegistry);
        Path zip = tempDir.resolve("client-portfolio-20260801T174009Z.zip");
        Files.writeString(zip, "twelve-bytes"); // exactly 12
        String checksum = sha256(Files.readAllBytes(zip));

        FeedArrivedResponse response = service.accept(request(zip.toString(), checksum, "SHA-256"));

        assertThat(response.status()).isEqualTo("accepted");
        verify(webhookEventRepository).saveAccepted(any());
    }

    @Test
    void acceptDoesNotPersistWhenFileMissing() {
        assertThatThrownBy(
                        () ->
                                service.accept(
                                        request(
                                                tempDir.resolve("missing.zip").toString(),
                                                "abc",
                                                "SHA-256")))
                .isInstanceOf(FeedFileNotFoundException.class);

        verifyNoInteractions(webhookEventRepository);
    }

    @Test
    void acceptDoesNotPersistWhenFileUnreadable() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174003Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        zip.toFile().setReadable(false);
        // Root / some CI filesystems ignore setReadable(false); skip rather than false-fail.
        Assumptions.assumeFalse(Files.isReadable(zip), "filesystem ignores setReadable(false)");

        try {
            assertThatThrownBy(() -> service.accept(request(zip.toString(), "abc", "SHA-256")))
                    .isInstanceOf(FeedFileReadException.class)
                    .extracting(ex -> ((FeedFileReadException) ex).eventId())
                    .isEqualTo("evt-1");
            verify(webhookEventRepository, never()).saveAccepted(any());
        } finally {
            zip.toFile().setReadable(true);
        }
    }

    @Test
    void acceptDoesNotReturnAcceptedWhenPersistFails() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174004Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(new IllegalStateException("db down"))
                .when(webhookEventRepository)
                .saveAccepted(request);

        assertThatThrownBy(() -> service.accept(request))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("db down");
    }

    @Test
    void acceptRetriesTransientDataAccessFailures() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174007Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(new DataAccessResourceFailureException("transient"))
                .doThrow(new DataAccessResourceFailureException("transient"))
                .doNothing()
                .when(webhookEventRepository)
                .saveAccepted(request);

        FeedArrivedResponse response = service.accept(request);

        assertThat(response.status()).isEqualTo("accepted");
        verify(webhookEventRepository, times(3)).saveAccepted(request);
    }

    @Test
    void acceptRejectsDuplicateAbsolutePathAsInvalidInput() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174005Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(
                        new DataIntegrityViolationException(
                                "duplicate",
                                new RuntimeException(
                                        "ERROR: duplicate key value violates unique constraint "
                                                + "\"webhook_event_absolute_path_uq\" "
                                                + "Detail: Key (absolute_path)=("
                                                + zip
                                                + ") already exists.")))
                .when(webhookEventRepository)
                .saveAccepted(request);

        assertThatThrownBy(() -> service.accept(request))
                .isInstanceOf(DuplicateFeedPathException.class)
                .hasMessageContaining("Feed file already registered")
                .hasMessageContaining(zip.toString());
        verify(webhookEventRepository, times(1)).saveAccepted(request);
    }

    @Test
    void acceptReturnsAcceptedWhenEventIdAlreadyRegisteredForSamePath() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174006Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(
                        new DataIntegrityViolationException(
                                "duplicate",
                                new RuntimeException(
                                        "ERROR: duplicate key value violates unique constraint "
                                                + "\"webhook_event_event_id_uq\" "
                                                + "Detail: Key (event_id)=(evt-1) already exists.")))
                .when(webhookEventRepository)
                .saveAccepted(request);
        when(webhookEventRepository.findAbsolutePathByEventId(eq("evt-1")))
                .thenReturn(Optional.of(zip.toString()));

        FeedArrivedResponse response = service.accept(request);

        assertThat(response.status()).isEqualTo("accepted");
        assertThat(response.eventId()).isEqualTo("evt-1");
        verify(webhookEventRepository, times(1)).saveAccepted(request);
        verify(webhookEventRepository).findAbsolutePathByEventId("evt-1");
    }

    @Test
    void acceptRejectsWhenEventIdAlreadyRegisteredForDifferentPath() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174007Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(
                        new DataIntegrityViolationException(
                                "duplicate",
                                new RuntimeException(
                                        "ERROR: duplicate key value violates unique constraint "
                                                + "\"webhook_event_event_id_uq\" "
                                                + "Detail: Key (event_id)=(evt-1) already exists.")))
                .when(webhookEventRepository)
                .saveAccepted(request);
        when(webhookEventRepository.findAbsolutePathByEventId(eq("evt-1")))
                .thenReturn(Optional.of("/other/landing/other.zip"));

        assertThatThrownBy(() -> service.accept(request))
                .isInstanceOf(DuplicateEventIdException.class)
                .hasMessageContaining("different absolute_path");
        verify(webhookEventRepository, times(1)).saveAccepted(request);
    }

    @Test
    void acceptRethrowsUnrelatedDataIntegrityViolations() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174008Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));
        FeedArrivedRequest request = request(zip.toString(), checksum, "SHA-256");
        Mockito.doThrow(
                        new DataIntegrityViolationException(
                                "duplicate",
                                new RuntimeException(
                                        "ERROR: duplicate key value violates unique constraint "
                                                + "\"some_other_uq\"")))
                .when(webhookEventRepository)
                .saveAccepted(request);

        assertThatThrownBy(() -> service.accept(request))
                .isInstanceOf(DataIntegrityViolationException.class);
        verify(webhookEventRepository, times(1)).saveAccepted(request);
    }

    private static FeedArrivedRequest request(String path, String checksum, String algorithm) {
        return new FeedArrivedRequest(
                "evt-1",
                "feed.arrived",
                Instant.parse("2026-08-01T17:40:00Z"),
                "harness",
                new FeedArrivedRequest.FeedPayload(path, checksum, algorithm));
    }

    private static String sha256(byte[] content) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(content));
    }
}
