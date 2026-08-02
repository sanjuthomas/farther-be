package com.farther.etl.kafka;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

import tools.jackson.databind.json.JsonMapper;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.springframework.kafka.support.Acknowledgment;

class PortfolioFeedListenerTest {

    private final JsonMapper objectMapper = JsonMapper.shared();
    private final PortfolioLoadService portfolioLoadService = Mockito.mock(PortfolioLoadService.class);
    private final Acknowledgment ack = Mockito.mock(Acknowledgment.class);
    private PortfolioFeedListener listener;

    @BeforeEach
    void setUp() {
        listener = new PortfolioFeedListener(objectMapper, portfolioLoadService);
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
    void doesNotAckOnConcurrentVersionConflict() throws Exception {
        doThrow(new ConcurrentVersionException("conflict"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        assertThatThrownBy(() -> listener.onMessage(
                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"/x\"}", ack))
                .isInstanceOf(ConcurrentVersionException.class);
        verify(ack, never()).acknowledge();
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
