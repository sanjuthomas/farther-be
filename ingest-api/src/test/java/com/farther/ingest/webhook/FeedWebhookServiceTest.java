package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.HexFormat;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class FeedWebhookServiceTest {

    private final FeedWebhookService service = new FeedWebhookService();

    @TempDir
    Path tempDir;

    @Test
    void acceptReturnsAcceptedWhenChecksumMatches() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174000Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        String checksum = sha256(Files.readAllBytes(zip));

        FeedArrivedResponse response = service.accept(request(zip.toString(), checksum, "SHA-256"));

        assertThat(response.eventId()).isEqualTo("evt-1");
        assertThat(response.status()).isEqualTo("accepted");
        assertThat(response.message()).isNull();
    }

    @Test
    void acceptRejectsWhenChecksumMismatches() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174001Z.zip");
        Files.writeString(zip, "portfolio-bytes");

        assertThatThrownBy(() -> service.accept(request(zip.toString(), "deadbeef", "SHA-256")))
                .isInstanceOf(ChecksumMismatchException.class)
                .hasMessageContaining("Checksum mismatch");
    }

    @Test
    void acceptRejectsWhenFileMissing() {
        assertThatThrownBy(() -> service.accept(request(tempDir.resolve("missing.zip").toString(), "abc", "SHA-256")))
                .isInstanceOf(FeedFileNotFoundException.class)
                .extracting(ex -> ((FeedFileNotFoundException) ex).status())
                .isEqualTo("rejected");
    }

    @Test
    void acceptRejectsWhenFileUnreadable() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174003Z.zip");
        Files.writeString(zip, "portfolio-bytes");
        zip.toFile().setReadable(false);

        try {
            assertThatThrownBy(() -> service.accept(request(zip.toString(), "abc", "SHA-256")))
                    .isInstanceOf(FeedFileReadException.class)
                    .extracting(ex -> ((FeedFileReadException) ex).eventId())
                    .isEqualTo("evt-1");
        } finally {
            zip.toFile().setReadable(true);
        }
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
