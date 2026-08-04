package com.farther.etl.observability;

import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

/** Ensures terminal-outcome counters exist at zero before the first scrape. */
@Component
public class EtlMetricsWarmup implements ApplicationRunner {

    private final MeterRegistry meterRegistry;

    public EtlMetricsWarmup(MeterRegistry meterRegistry) {
        this.meterRegistry = meterRegistry;
    }

    @Override
    public void run(ApplicationArguments args) {
        EtlMetrics.warmPipelineTerminal(meterRegistry);
    }
}
