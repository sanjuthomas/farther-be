package com.farther.stager.unzip;

import java.nio.file.Path;

public record StagedFile(
        String zipFileName,
        String fileName,
        String clientId,
        Path absolutePath
) {
}
