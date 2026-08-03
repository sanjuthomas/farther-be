package com.farther.ingest.webhook;

import jakarta.validation.ConstraintValidator;
import jakarta.validation.ConstraintValidatorContext;

public class SupportedChecksumAlgorithmValidator
        implements ConstraintValidator<SupportedChecksumAlgorithm, String> {

    @Override
    public boolean isValid(String value, ConstraintValidatorContext context) {
        if (value == null || value.isBlank()) {
            // Defer to @NotBlank
            return true;
        }
        if (SupportedChecksumAlgorithms.isSupported(value)) {
            return true;
        }

        context.disableDefaultConstraintViolation();
        context.buildConstraintViolationWithTemplate(
                        SupportedChecksumAlgorithms.unsupportedMessage(value))
                .addConstraintViolation();
        return false;
    }
}
