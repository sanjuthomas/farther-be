package com.farther.etl.config;

import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedFailureClassifier;
import com.farther.etl.dlq.PoisonFeedException;
import java.nio.file.NoSuchFileException;
import java.util.function.BiFunction;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.kafka.listener.ConsumerRecordRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.BackOff;
import org.springframework.util.backoff.FixedBackOff;
import tools.jackson.core.JacksonException;

@Configuration
public class KafkaErrorHandlerConfig {

    @Bean
    public DefaultErrorHandler kafkaErrorHandler(
            FeedDlqService feedDlqService, EtlProperties properties) {
        int unknownMaxAttempts = Math.max(1, properties.getUnknownRetry().getMaxAttempts());
        long unknownIntervalMs = Math.max(0L, properties.getUnknownRetry().getInitialIntervalMs());
        long transientIntervalMs = Math.max(0L, properties.getDbRetry().getInitialIntervalMs());

        DefaultErrorHandler handler =
                new DefaultErrorHandler(
                        recoverer(feedDlqService, unknownMaxAttempts),
                        new FixedBackOff(unknownIntervalMs, Math.max(0L, unknownMaxAttempts - 1L)));
        handler.setBackOffFunction(
                backOffFunction(unknownMaxAttempts, unknownIntervalMs, transientIntervalMs));
        handler.addNotRetryableExceptions(
                PoisonFeedException.class,
                IllegalArgumentException.class,
                NoSuchFileException.class,
                DataIntegrityViolationException.class,
                JacksonException.class);
        return handler;
    }

    static ConsumerRecordRecoverer recoverer(
            FeedDlqService feedDlqService, int unknownMaxAttempts) {
        return (ConsumerRecord<?, ?> record, Exception exception) -> {
            if (FeedFailureClassifier.isTransient(exception)) {
                // Invariant: never skip a transient failure into DLQ / past the offset.
                throw new IllegalStateException(
                        "Refusing to recover/skip transient Kafka failure", exception);
            }
            // Only skip after durable DLQ write. If insert fails, rethrow → no commit.
            feedDlqService.recordFromKafkaRecord(record, exception, unknownMaxAttempts);
        };
    }

    static BiFunction<ConsumerRecord<?, ?>, Exception, BackOff> backOffFunction(
            int unknownMaxAttempts, long unknownIntervalMs, long transientIntervalMs) {
        return (record, exception) -> {
            if (FeedFailureClassifier.isTransient(exception)) {
                return new FixedBackOff(transientIntervalMs, FixedBackOff.UNLIMITED_ATTEMPTS);
            }
            if (FeedFailureClassifier.isPoison(exception)) {
                // Should normally be handled in the listener; fail fast to recoverer if thrown.
                return new FixedBackOff(0L, 0L);
            }
            return new FixedBackOff(unknownIntervalMs, Math.max(0L, unknownMaxAttempts - 1L));
        };
    }
}
