package com.farther.stager.unzip;

import java.nio.file.Path;
import java.util.List;

public record StagingResult(Path extractDir, List<StagedFile> files) {
}
