package com.farther.extractor.unzip;

import java.nio.file.Path;

public record ExtractedFile(
        String zipFileName,
        String fileName,
        String clientId,
        Path absolutePath
) {
}
