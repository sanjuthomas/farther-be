package com.farther.etl.kafka;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.kafka.support.Acknowledgment;
import tools.jackson.databind.json.JsonMapper;

class PortfolioFeedListenerTest {

    private final JsonMapper objectMapper = JsonMapper.shared();
    private final PortfolioLoadService portfolioLoadService =
            Mockito.mock(PortfolioLoadService.class);
    private final FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
    private final Acknowledgment ack = Mockito.mock(Acknowledgment.class);
    private final Retry dbRetry =
            Retry.of(
                    "dbRetry",
                    RetryConfig.custom()
                            .maxAttempts(3)
                            .intervalFunction(
                                    IntervalFunction.ofExponentialBackoff(
                                            Duration.ofMillis(1), 1.0))
                            .retryExceptions(DataAccessResourceFailureException.class)
                            .ignoreExceptions(
                                    DataIntegrityViolationException.class,
                                    EmptyResultDataAccessException.class)
                            .build());
    private PortfolioFeedListener listener;
    private ConsumerRecord<String, String> record;

    @BeforeEach
    void setUp() {
        listener =
                new PortfolioFeedListener(
                        objectMapper, portfolioLoadService, feedDlqService, dbRetry);
        record = new ConsumerRecord<>("portfolio", 0, 42L, "CLT-1", "{}");
    }

    @Test
    void acknowledgesOnSuccess() throws Exception {
        String payload =
                """
                {"id":1,"client_id":"CLT-1","absolute_path":"/farther-feed/staging/z/CLT-1.json"}
                """;
        record = new ConsumerRecord<>("portfolio", 0, 42L, "CLT-1", payload);

        listener.onMessage(payload, record, ack);

        ArgumentCaptor<FeedFileMessage> captor = ArgumentCaptor.forClass(FeedFileMessage.class);
        verify(portfolioLoadService).loadFeedFile(captor.capture());
        assertThat(captor.getValue().getClientId()).isEqualTo("CLT-1");
        assertThat(captor.getValue().getAbsolutePath())
                .isEqualTo("/farther-feed/staging/z/CLT-1.json");
        verify(ack).acknowledge();
        verify(feedDlqService, never()).recordPoison(any(), any(), any(), anyInt());
    }

    @Test
    void retriesTransientDataAccessFailuresThenAcks() throws Exception {
        doThrow(new DataAccessResourceFailureException("transient"))
                .doThrow(new DataAccessResourceFailureException("transient"))
                .doNothing()
                .when(portfolioLoadService)
                .loadFeedFile(any());

        listener.onMessage("{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", record, ack);

        verify(portfolioLoadService, times(3)).loadFeedFile(any());
        verify(ack).acknowledge();
    }

    @Test
    void doesNotAckOnConcurrentVersionConflict() throws Exception {
        doThrow(new ConcurrentVersionException("conflict"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        assertThatThrownBy(
                        () ->
                                listener.onMessage(
                                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}",
                                        record,
                                        ack))
                .isInstanceOf(ConcurrentVersionException.class);
        verify(ack, never()).acknowledge();
        verify(portfolioLoadService, times(1)).loadFeedFile(any());
        verify(feedDlqService, never()).recordPoison(any(), any(), any(), anyInt());
    }

    @Test
    void poisonFailureWritesDlqThenAcks() throws Exception {
        doThrow(new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "total_value mismatch"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        listener.onMessage("{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", record, ack);

        verify(feedDlqService).recordPoison(any(), any(), eq(record), eq(1));
        verify(ack).acknowledge();
    }

    @Test
    void unknownFailureDoesNotAck() throws Exception {
        doThrow(new IllegalStateException("boom")).when(portfolioLoadService).loadFeedFile(any());

        assertThatThrownBy(
                        () ->
                                listener.onMessage(
                                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}",
                                        record,
                                        ack))
                .isInstanceOf(IllegalStateException.class);
        verify(ack, never()).acknowledge();
        verify(feedDlqService, never()).recordPoison(any(), any(), any(), anyInt());
    }

    @Test
    void invalidCoordinatesWriteDlqThenAck() throws Exception {
        listener.onMessage("not-json", record, ack);

        verify(feedDlqService)
                .record(
                        any(),
                        eq("not-json"),
                        eq(FeedErrorCode.COORDINATES_INVALID),
                        any(),
                        eq("portfolio"),
                        eq(0),
                        eq(42L),
                        eq(1));
        verify(ack).acknowledge();
        verify(portfolioLoadService, never()).loadFeedFile(any());
    }

    @Test
    void transientFailureAfterRetryExhaustionIsRethrown() throws Exception {
        doThrow(new DataAccessResourceFailureException("db down"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        assertThatThrownBy(
                        () ->
                                listener.onMessage(
                                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}",
                                        record,
                                        ack))
                .isInstanceOf(DataAccessResourceFailureException.class);
        verify(ack, never()).acknowledge();
        verify(feedDlqService, never()).recordPoison(any(), any(), any(), anyInt());
    }
}
