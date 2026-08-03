package com.farther.etl.outbox;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.config.EtlProperties;
import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.PoisonFeedException;
import com.farther.etl.feed.FeedFileMessage;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.DuplicatePayloadException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.sql.SQLException;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.TransactionStatus;
import org.springframework.transaction.support.SimpleTransactionStatus;

class FeedFileOutboxPollerTest {

    private final FeedFileOutboxRepository outboxRepository =
            Mockito.mock(FeedFileOutboxRepository.class);
    private final PortfolioLoadService portfolioLoadService =
            Mockito.mock(PortfolioLoadService.class);
    private final FeedDlqService feedDlqService = Mockito.mock(FeedDlqService.class);
    private final PlatformTransactionManager opsTxManager =
            Mockito.mock(PlatformTransactionManager.class);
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

    private FeedFileOutboxPoller poller;

    @BeforeEach
    void setUp() {
        EtlProperties properties = new EtlProperties();
        properties.setInstanceId("etl-1");
        properties.setOutboxBatchSize(100);
        properties.setOutboxLeaseMs(600_000L);
        properties.getUnknownRetry().setMaxAttempts(3);
        properties.getUnknownRetry().setInitialIntervalMs(0);

        when(opsTxManager.getTransaction(any(TransactionDefinition.class)))
                .thenReturn(new SimpleTransactionStatus());
        Mockito.doNothing().when(opsTxManager).commit(any(TransactionStatus.class));
        Mockito.doNothing().when(opsTxManager).rollback(any(TransactionStatus.class));
        when(outboxRepository.heartbeat(anyLong(), eq("etl-1"))).thenReturn(true);

        poller =
                new FeedFileOutboxPoller(
                        outboxRepository,
                        portfolioLoadService,
                        feedDlqService,
                        properties,
                        dbRetry,
                        opsTxManager);
    }

    private static FeedFileOutboxRow row(long id) {
        return new FeedFileOutboxRow(
                id,
                1L,
                "evt-1",
                "feed.zip",
                "CLT-1.json",
                "CLT-1",
                "/farther-feed/staging/feed.zip/CLT-1.json",
                OffsetDateTime.parse("2026-01-01T00:00:00Z"));
    }

    @Test
    void doesNothingWhenOutboxEmpty() throws Exception {
        when(outboxRepository.claimUnprocessed(eq("etl-1"), anyInt(), anyLong()))
                .thenReturn(List.of());

        poller.drainOutbox();

        verify(portfolioLoadService, never()).loadFeedFile(any());
    }

    @Test
    void loadsAndMarksProcessedOnSuccess() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));

        poller.drainOutbox();

        verify(outboxRepository).heartbeat(9L, "etl-1");
        verify(portfolioLoadService).loadFeedFile(any(FeedFileMessage.class));
        verify(outboxRepository).markProcessed(9L, "etl-1");
        verify(feedDlqService, never()).recordPoison(any(), any(), anyInt());
    }

    @Test
    void skipsWhenHeartbeatFails() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        when(outboxRepository.heartbeat(9L, "etl-1")).thenReturn(false);

        poller.drainOutbox();

        verify(portfolioLoadService, never()).loadFeedFile(any());
        verify(outboxRepository, never()).markProcessed(anyLong(), any());
        verify(feedDlqService, never()).recordPoison(any(), any(), anyInt());
    }

    @Test
    void poisonGoesToDlqThenMarkedProcessed() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(new PoisonFeedException(FeedErrorCode.MALFORMED_JSON, "bad"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        poller.drainOutbox();

        verify(feedDlqService).recordPoison(any(), any(), eq(1));
        verify(outboxRepository).markProcessed(9L, "etl-1");
        verify(outboxRepository, never()).releaseClaim(anyLong(), any());
    }

    @Test
    void transientFailureReleasesClaim() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(new DataAccessResourceFailureException("db down"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        poller.drainOutbox();

        verify(outboxRepository).releaseClaim(9L, "etl-1");
        verify(outboxRepository, never()).markProcessed(anyLong(), any());
        verify(feedDlqService, never()).recordPoison(any(), any(), anyInt());
    }

    @Test
    void uniqueViolationReleasesClaimWithoutDlq() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(
                        new DuplicateKeyException(
                                "duplicate", new SQLException("duplicate key", "23505")))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        poller.drainOutbox();

        verify(outboxRepository).releaseClaim(9L, "etl-1");
        verify(outboxRepository, never()).markProcessed(anyLong(), any());
        verify(feedDlqService, never()).recordPoison(any(), any(), anyInt());
    }

    @Test
    void duplicatePayloadMarksProcessedWithoutDlq() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(new DuplicatePayloadException("abc123", "CLT-1.json", null))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        poller.drainOutbox();

        verify(outboxRepository).markProcessed(9L, "etl-1");
        verify(outboxRepository, never()).releaseClaim(anyLong(), any());
        verify(feedDlqService, never()).recordPoison(any(), any(), anyInt());
    }

    @Test
    void concurrentVersionReleasesClaim() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(new ConcurrentVersionException("conflict"))
                .when(portfolioLoadService)
                .loadFeedFile(any());

        poller.drainOutbox();

        verify(outboxRepository).releaseClaim(9L, "etl-1");
        verify(outboxRepository, never()).markProcessed(anyLong(), any());
    }

    @Test
    void unknownExhaustsRetriesThenDlq() throws Exception {
        when(outboxRepository.claimUnprocessed("etl-1", 100, 600L)).thenReturn(List.of(row(9L)));
        doThrow(new IllegalStateException("weird")).when(portfolioLoadService).loadFeedFile(any());

        poller.drainOutbox();

        verify(portfolioLoadService, times(3)).loadFeedFile(any());
        verify(feedDlqService).recordPoison(any(), any(), eq(3));
        verify(outboxRepository).markProcessed(9L, "etl-1");
    }
}
