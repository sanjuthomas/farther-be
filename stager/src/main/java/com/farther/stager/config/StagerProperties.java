package com.farther.stager.config;

import java.nio.file.Path;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "stager")
public record StagerProperties(
        String instanceId,
        Path stagingDir,
        long fixedDelayMs
) {
}
