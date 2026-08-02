package com.farther.extractor.unzip;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ZipExtractorTest {

    private final ZipExtractor extractor = new ZipExtractor();

    @TempDir
    Path tempDir;

    @Test
    void extractPreservesEntryNamesAndReturnsCoordinates() throws Exception {
        Path zip = tempDir.resolve("client-portfolio-20260801T174000Z.zip");
        try (OutputStream out = Files.newOutputStream(zip);
                ZipOutputStream zipOut = new ZipOutputStream(out)) {
            zipOut.putNextEntry(new ZipEntry("CLT-29481.json"));
            zipOut.write("{\"client_id\":\"CLT-29481\"}".getBytes(StandardCharsets.UTF_8));
            zipOut.closeEntry();
            zipOut.putNextEntry(new ZipEntry("nested/CLT-10001.json"));
            zipOut.write("{}".getBytes(StandardCharsets.UTF_8));
            zipOut.closeEntry();
        }

        Path staging = tempDir.resolve("staging");
        ExtractionResult result = extractor.extract(zip, staging);

        assertThat(result.extractDir()).isEqualTo(staging.resolve("client-portfolio-20260801T174000Z.zip"));
        assertThat(result.files()).hasSize(2);
        assertThat(result.files())
                .extracting(ExtractedFile::fileName)
                .containsExactlyInAnyOrder("CLT-29481.json", "nested/CLT-10001.json");
        assertThat(result.files())
                .extracting(ExtractedFile::clientId)
                .containsExactlyInAnyOrder("CLT-29481", "CLT-10001");
        assertThat(result.files())
                .allMatch(file -> file.zipFileName().equals("client-portfolio-20260801T174000Z.zip"));
        assertThat(result.extractDir().resolve("CLT-29481.json")).exists();
        assertThat(result.extractDir().resolve("nested/CLT-10001.json")).exists();
    }

    @Test
    void extractRejectsZipSlip() throws Exception {
        Path zip = tempDir.resolve("evil.zip");
        try (OutputStream out = Files.newOutputStream(zip);
                ZipOutputStream zipOut = new ZipOutputStream(out)) {
            zipOut.putNextEntry(new ZipEntry("../outside.json"));
            zipOut.write("{}".getBytes(StandardCharsets.UTF_8));
            zipOut.closeEntry();
        }

        assertThatThrownBy(() -> extractor.extract(zip, tempDir.resolve("staging")))
                .isInstanceOf(java.io.IOException.class)
                .hasMessageContaining("escapes");
    }

    @Test
    void extractFailsWhenZipMissing() {
        assertThatThrownBy(() -> extractor.extract(tempDir.resolve("missing.zip"), tempDir.resolve("staging")))
                .isInstanceOf(java.io.IOException.class)
                .hasMessageContaining("not found");
    }

    @Test
    void clientIdFromFileNameStripsExtensionAndPath() {
        assertThat(ZipExtractor.clientIdFromFileName("CLT-1.json")).isEqualTo("CLT-1");
        assertThat(ZipExtractor.clientIdFromFileName("nested/CLT-2.json")).isEqualTo("CLT-2");
    }
}
