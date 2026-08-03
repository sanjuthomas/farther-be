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
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.kafka.listener.ConsumerRecordRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.BackOff;
import org.springframework.util.backoff.FixedBackOff;

class KafkaErrorHandlerConfigTest {

    @Test
    void buildsHandlerWithNotRetryablePoisonTypes() {
        FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
        EtlProperties properties = new EtlProperties();
        properties.getUnknownRetry().setMaxAttempts(3);
        properties.getUnknownRetry().setInitialIntervalMs(10L);

        DefaultErrorHandler handler =
                new KafkaErrorHandlerConfig().kafkaErrorHandler(feedDlqService, properties);
        assertThat(handler).isNotNull();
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
                        () -> recoverer.accept(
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
