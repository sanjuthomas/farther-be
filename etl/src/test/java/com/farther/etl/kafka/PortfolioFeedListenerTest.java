package com.farther.etl.kafka;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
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
    private final PortfolioLoadService portfolioLoadService = Mockito.mock(PortfolioLoadService.class);
    private final Acknowledgment ack = Mockito.mock(Acknowledgment.class);
    private final Retry dbRetry = Retry.of(
            "dbRetry",
            RetryConfig.custom()
                    .maxAttempts(3)
                    .intervalFunction(IntervalFunction.ofExponentialBackoff(Duration.ofMillis(1), 1.0))
                    .retryExceptions(DataAccessResourceFailureException.class)
                    .ignoreExceptions(
                            DataIntegrityViolationException.class, EmptyResultDataAccessException.class)
                    .build());
    private PortfolioFeedListener listener;

    @BeforeEach
    void setUp() {
        listener = new PortfolioFeedListener(objectMapper, portfolioLoadService, dbRetry);
    }

    @Test
    void acknowledgesOnSuccess() throws Exception {
        String payload =
                """
                {"id":1,"client_id":"CLT-1","absolute_path":"/farther-feed/staging/z/CLT-1.json"}
                """;

        listener.onMessage(payload, ack);

        ArgumentCaptor<FeedFileMessage> captor = ArgumentCaptor.forClass(FeedFileMessage.class);
        verify(portfolioLoadService).loadFeedFile(captor.capture());
        assertThat(captor.getValue().getClientId()).isEqualTo("CLT-1");
        assertThat(captor.getValue().getAbsolutePath()).isEqualTo("/farther-feed/staging/z/CLT-1.json");
        verify(ack).acknowledge();
    }

    @Test
    void retriesTransientDataAccessFailuresThenAcks() throws Exception {
        doThrow(new DataAccessResourceFailureException("transient"))
                .doThrow(new DataAccessResourceFailureException("transient"))
                .doNothing()
                .when(portfolioLoadService)
                .loadFeedFile(any());

        listener.onMessage(
                "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", ack);

        verify(portfolioLoadService, times(3)).loadFeedFile(any());
        verify(ack).acknowledge();
    }

    @Test
    void doesNotAckOnConcurrentVersionConflict() throws Exception {
        doThrow(new ConcurrentVersionException("conflict"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        assertThatThrownBy(() -> listener.onMessage(
                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", ack))
                .isInstanceOf(ConcurrentVersionException.class);
        verify(ack, never()).acknowledge();
        verify(portfolioLoadService, times(1)).loadFeedFile(any());
    }

    @Test
    void doesNotAckOnGenericFailure() throws Exception {
        doThrow(new IllegalStateException("boom")).when(portfolioLoadService).loadFeedFile(any());

        assertThatThrownBy(() -> listener.onMessage(
                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", ack))
                .isInstanceOf(IllegalStateException.class);
        verify(ack, never()).acknowledge();
    }
}
