package com.farther.extractor.unzip;

import java.nio.file.Path;
import java.util.List;

public record ExtractionResult(Path extractDir, List<ExtractedFile> files) {
}
