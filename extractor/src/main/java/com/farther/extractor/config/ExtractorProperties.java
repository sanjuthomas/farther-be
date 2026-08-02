package com.farther.extractor.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "extractor")
public record ExtractorProperties(
        String instanceId,
        Path stagingDir,
        long fixedDelayMs
) {
}
