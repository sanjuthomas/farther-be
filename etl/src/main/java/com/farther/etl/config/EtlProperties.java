package com.farther.etl.config;

import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;

@Data
@ConfigurationProperties(prefix = "etl")
public class EtlProperties {
    private String topic = "portfolio";
}
