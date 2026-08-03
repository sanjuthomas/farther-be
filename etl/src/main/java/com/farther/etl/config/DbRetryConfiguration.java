package com.farther.etl.config;

import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataAccessException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.transaction.TransactionException;

@Configuration
public class DbRetryConfiguration {

    public static final String DB_RETRY = "dbRetry";

    @Bean(name = DB_RETRY)
    public Retry dbRetry(EtlProperties properties) {
        EtlProperties.DbRetry settings = properties.getDbRetry();
        RetryConfig config =
                RetryConfig.custom()
                        .maxAttempts(settings.getMaxAttempts())
                        .intervalFunction(
                                IntervalFunction.ofExponentialRandomBackoff(
                                        Duration.ofMillis(settings.getInitialIntervalMs()),
                                        settings.getMultiplier(),
                                        settings.getRandomizationFactor()))
                        .retryExceptions(DataAccessException.class, TransactionException.class)
                        .ignoreExceptions(
                                DataIntegrityViolationException.class,
                                EmptyResultDataAccessException.class)
                        .build();
        return Retry.of(DB_RETRY, config);
    }
}
