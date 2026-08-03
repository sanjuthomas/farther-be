package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;

import jakarta.validation.ConstraintViolation;
import jakarta.validation.Validation;
import jakarta.validation.Validator;
import java.time.Instant;
import java.util.Set;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class SupportedChecksumAlgorithmValidatorTest {

    private Validator validator;

    @BeforeEach
    void setUp() {
        validator = Validation.buildDefaultValidatorFactory().getValidator();
    }

    @Test
    void acceptsSha256() {
        Set<ConstraintViolation<FeedArrivedRequest>> violations =
                validator.validate(request("SHA-256"));
        assertThat(violations).isEmpty();
    }

    @Test
    void rejectsUnknownAlgorithmWithAcceptedValuesMessage() {
        Set<ConstraintViolation<FeedArrivedRequest>> violations =
                validator.validate(request("MD5"));
        assertThat(violations).isNotEmpty();
        assertThat(violations.iterator().next().getMessage())
                .contains("MD5")
                .contains("Accepted values: SHA-256");
    }

    private static FeedArrivedRequest request(String algorithm) {
        return new FeedArrivedRequest(
                "evt-1",
                "feed.arrived",
                Instant.parse("2026-08-01T17:40:00Z"),
                "harness",
                new FeedArrivedRequest.FeedPayload("/tmp/x.zip", "abc", algorithm));
    }
}
