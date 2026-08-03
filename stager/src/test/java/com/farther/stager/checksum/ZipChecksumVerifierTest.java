package com.farther.stager.checksum;

import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ZipChecksumVerifierTest {

    private final ZipChecksumVerifier verifier = new ZipChecksumVerifier();

    @TempDir Path tempDir;

    @Test
    void acceptsMatchingChecksum() throws Exception {
        Path zip = tempDir.resolve("a.zip");
        Files.writeString(zip, "portfolio");
        String checksum = ZipChecksumVerifier.sha256Hex(zip);

        assertThatCode(() -> verifier.verify(zip, checksum, "SHA-256")).doesNotThrowAnyException();
    }

    @Test
    void rejectsMismatch() throws Exception {
        Path zip = tempDir.resolve("b.zip");
        Files.writeString(zip, "portfolio");

        assertThatThrownBy(() -> verifier.verify(zip, "deadbeef", "SHA-256"))
                .isInstanceOf(java.io.IOException.class)
                .hasMessageContaining("Checksum mismatch");
    }
}
