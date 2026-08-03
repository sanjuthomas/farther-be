package com.farther.stager.path;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class LandingPathJailTest {

    @TempDir Path tempDir;

    @Test
    void acceptsPathInsideLanding() throws Exception {
        Path zip = tempDir.resolve("feed.zip");
        Files.writeString(zip, "x");

        Path resolved = LandingPathJail.resolveInside(tempDir, zip);

        assertThat(resolved).isEqualTo(zip.toRealPath());
    }

    @Test
    void rejectsPathOutsideLanding() throws Exception {
        Path outside = Files.createTempFile("outside-", ".zip");
        try {
            assertThatThrownBy(() -> LandingPathJail.resolveInside(tempDir, outside))
                    .isInstanceOf(java.io.IOException.class)
                    .hasMessageContaining("escapes landing root");
        } finally {
            Files.deleteIfExists(outside);
        }
    }
}
