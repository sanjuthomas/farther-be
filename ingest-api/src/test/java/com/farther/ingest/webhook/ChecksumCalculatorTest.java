package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ChecksumCalculatorTest {

    @TempDir Path tempDir;

    @Test
    void computesSha256Hex() throws Exception {
        Path file = tempDir.resolve("feed.zip");
        byte[] content = "farther-feed".getBytes();
        Files.write(file, content);

        String expected =
                HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(content));
        assertThat(ChecksumCalculator.compute(file, "SHA-256")).isEqualTo(expected);
        assertThat(ChecksumCalculator.compute(file, "sha-256")).isEqualTo(expected);
    }

    @Test
    void rejectsUnsupportedAlgorithm() throws Exception {
        Path file = tempDir.resolve("feed.zip");
        Files.writeString(file, "x");

        assertThatThrownBy(() -> ChecksumCalculator.compute(file, "MD5"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("Accepted values: SHA-256")
                .hasMessageContaining("MD5");
    }
}
