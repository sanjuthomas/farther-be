package com.farther.stager.config;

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
    public Retry dbRetry(StagerProperties properties) {
        StagerProperties.DbRetry settings = properties.dbRetry();
        RetryConfig config =
                RetryConfig.custom()
                        .maxAttempts(settings.maxAttempts())
                        .intervalFunction(
                                IntervalFunction.ofExponentialRandomBackoff(
                                        Duration.ofMillis(settings.initialIntervalMs()),
                                        settings.multiplier(),
                                        settings.randomizationFactor()))
                        .retryExceptions(DataAccessException.class, TransactionException.class)
                        .ignoreExceptions(
                                DataIntegrityViolationException.class,
                                EmptyResultDataAccessException.class)
                        .build();
        return Retry.of(DB_RETRY, config);
    }
}
