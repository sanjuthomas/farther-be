package com.farther.stager.publish;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.config.StagerProperties;
import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.support.SendResult;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

class FeedFilePublisherTest {

    private final FeedFileOutboxRepository outboxRepository =
            Mockito.mock(FeedFileOutboxRepository.class);

    @SuppressWarnings("unchecked")
    private final KafkaTemplate<String, String> kafkaTemplate = Mockito.mock(KafkaTemplate.class);

    private final PlatformTransactionManager txManager =
            Mockito.mock(PlatformTransactionManager.class);
    private final StagerProperties properties =
            new StagerProperties(
                    "stager-1",
                    Path.of("/farther-feed/landing"),
                    Path.of("/farther-feed/staging"),
                    "portfolio",
                    2500L,
                    1000L,
                    100,
                    3,
                    300_000L,
                    300_000L,
                    new StagerProperties.DbRetry(3, 1L, 2.0, 0.0));
    private final FeedFilePublisher publisher =
            new FeedFilePublisher(outboxRepository, kafkaTemplate, properties, txManager);

    @BeforeEach
    void bindTransaction() {
        when(txManager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
    }

    @Test
    void publishDoesNothingWhenOutboxEmpty() {
        when(outboxRepository.lockNextUnpublished(anyInt())).thenReturn(List.of());

        publisher.publishUnpublished();

        verify(kafkaTemplate, never()).send(any(), any(), any());
        verify(outboxRepository, never()).markPublished(org.mockito.ArgumentMatchers.anyLong());
    }

    @Test
    void publishProducesThenMarksPublished() {
        FeedFileOutboxRow row =
                new FeedFileOutboxRow(
                        7L,
                        3L,
                        "evt-1",
                        "a.zip",
                        "CLT-1.json",
                        "CLT-1",
                        "/farther-feed/staging/a.zip/CLT-1.json",
                        OffsetDateTime.parse("2026-08-03T12:00:00Z"));
        when(outboxRepository.lockNextUnpublished(100)).thenReturn(List.of(row));
        CompletableFuture<SendResult<String, String>> future = new CompletableFuture<>();
        future.complete(null);
        when(kafkaTemplate.send(eq("portfolio"), eq("CLT-1"), any())).thenReturn(future);

        publisher.publishUnpublished();

        ArgumentCaptor<String> payload = ArgumentCaptor.forClass(String.class);
        verify(kafkaTemplate).send(eq("portfolio"), eq("CLT-1"), payload.capture());
        org.assertj.core.api.Assertions.assertThat(payload.getValue())
                .contains("\"id\":7")
                .contains("\"client_id\":\"CLT-1\"");
        verify(outboxRepository).markPublished(7L);
    }
}
