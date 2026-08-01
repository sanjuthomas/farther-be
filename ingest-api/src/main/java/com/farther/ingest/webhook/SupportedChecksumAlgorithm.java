package com.farther.ingest.webhook;

import jakarta.validation.Constraint;
import jakarta.validation.Payload;
import java.lang.annotation.Documented;
import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

@Documented
@Constraint(validatedBy = SupportedChecksumAlgorithmValidator.class)
@Target({ElementType.FIELD, ElementType.PARAMETER, ElementType.RECORD_COMPONENT})
@Retention(RetentionPolicy.RUNTIME)
public @interface SupportedChecksumAlgorithm {

    String message() default "Unsupported checksum algorithm. Accepted values: SHA-256";

    Class<?>[] groups() default {};

    Class<? extends Payload>[] payload() default {};
}
