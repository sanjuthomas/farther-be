package com.farther.etl.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;

import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.load.ConcurrentVersionException;
import java.lang.reflect.Field;
import java.util.function.BiFunction;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.kafka.listener.ConsumerRecordRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.kafka.listener.FailedRecordProcessor;
import org.springframework.util.backoff.BackOff;
import org.springframework.util.backoff.FixedBackOff;

class KafkaErrorHandlerConfigTest {

    @Test
    void buildsHandlerWithNotRetryablePoisonTypes() throws Exception {
        FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
        EtlProperties properties = new EtlProperties();
        properties.getUnknownRetry().setMaxAttempts(5);
        properties.getUnknownRetry().setInitialIntervalMs(25L);
        properties.getDbRetry().setInitialIntervalMs(7L);

        DefaultErrorHandler handler =
                new KafkaErrorHandlerConfig().kafkaErrorHandler(feedDlqService, properties);
        assertThat(handler).isNotNull();

        Field userBackOffField =
                FailedRecordProcessor.class.getDeclaredField("userBackOffFunction");
        userBackOffField.setAccessible(true);
        @SuppressWarnings("unchecked")
        BiFunction<ConsumerRecord<?, ?>, Exception, BackOff> userBackOff =
                (BiFunction<ConsumerRecord<?, ?>, Exception, BackOff>)
                        userBackOffField.get(handler);
        assertThat(userBackOff).isNotNull();
        BackOff poisonBackOff =
                userBackOff.apply(null, new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "bad"));
        assertThat(poisonBackOff).isInstanceOf(FixedBackOff.class);
        assertThat(((FixedBackOff) poisonBackOff).getMaxAttempts()).isZero();

        assertThat(handler.removeClassification(IllegalArgumentException.class)).isFalse();
        DefaultErrorHandler retryProbe =
                new KafkaErrorHandlerConfig().kafkaErrorHandler(feedDlqService, properties);
        assertThat(retryProbe.removeClassification(IllegalStateException.class)).isNull();

        Field trackerField = FailedRecordProcessor.class.getDeclaredField("failureTracker");
        trackerField.setAccessible(true);
        Object tracker = trackerField.get(handler);
        Field defaultBackOffField = tracker.getClass().getDeclaredField("backOff");
        defaultBackOffField.setAccessible(true);
        FixedBackOff defaultBackOff = (FixedBackOff) defaultBackOffField.get(tracker);
        assertThat(defaultBackOff.getInterval()).isEqualTo(25L);
        assertThat(defaultBackOff.getMaxAttempts()).isEqualTo(4L);
    }

    @Test
    void recovererWritesDlqForUnknownFailures() {
        FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
        ConsumerRecordRecoverer recoverer = KafkaErrorHandlerConfig.recoverer(feedDlqService, 3);
        ConsumerRecord<String, String> record =
                new ConsumerRecord<>("portfolio", 0, 1L, "CLT-1", "{}");

        recoverer.accept(record, new IllegalStateException("unknown"));

        verify(feedDlqService).recordFromKafkaRecord(eq(record), any(Exception.class), eq(3));
    }

    @Test
    void recovererRefusesTransientFailures() {
        FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
        ConsumerRecordRecoverer recoverer = KafkaErrorHandlerConfig.recoverer(feedDlqService, 3);

        assertThatThrownBy(
                        () ->
                                recoverer.accept(
                                        new ConsumerRecord<>("portfolio", 0, 1L, "k", "v"),
                                        new ConcurrentVersionException("conflict")))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("Refusing to recover/skip transient");
    }

    @Test
    void backOffIsImmediateForPoisonAndUnlimitedForTransient() {
        var backOffFunction = KafkaErrorHandlerConfig.backOffFunction(4, 25L, 7L);

        BackOff poison =
                backOffFunction.apply(
                        null, new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "bad"));
        assertThat(poison).isInstanceOf(FixedBackOff.class);
        assertThat(((FixedBackOff) poison).getMaxAttempts()).isEqualTo(0L);

        BackOff transientBackOff =
                backOffFunction.apply(null, new ConcurrentVersionException("conflict"));
        assertThat(transientBackOff).isInstanceOf(FixedBackOff.class);
        assertThat(((FixedBackOff) transientBackOff).getMaxAttempts())
                .isEqualTo(FixedBackOff.UNLIMITED_ATTEMPTS);
        assertThat(((FixedBackOff) transientBackOff).getInterval()).isEqualTo(7L);

        BackOff unknown = backOffFunction.apply(null, new IllegalStateException("boom"));
        assertThat(unknown).isInstanceOf(FixedBackOff.class);
        assertThat(((FixedBackOff) unknown).getInterval()).isEqualTo(25L);
        assertThat(((FixedBackOff) unknown).getMaxAttempts()).isEqualTo(3L);
    }
}
