package com.farther.etl.dlq;

import com.farther.etl.feed.FeedFileMessage;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

@Slf4j
@Service
public class FeedDlqService {

    private final FeedDlqRepository feedDlqRepository;
    private final TransactionTemplate tx;

    public FeedDlqService(
            FeedDlqRepository feedDlqRepository, PlatformTransactionManager transactionManager) {
        this.feedDlqRepository = feedDlqRepository;
        this.tx = new TransactionTemplate(transactionManager);
    }

    /**
     * Persist a DLQ row. Throws if the insert fails so the caller must not mark the outbox row
     * processed. When called inside an existing transaction, joins it (load/DLQ + processed_at).
     */
    public void record(
            FeedFileMessage message,
            String payload,
            FeedErrorCode errorCode,
            String detail,
            int attemptCount) {
        String safeDetail =
                detail == null || detail.isBlank() ? errorCode.name() : truncate(detail, 4000);
        tx.executeWithoutResult(
                status ->
                        feedDlqRepository.insert(
                                message == null ? null : message.getClientId(),
                                message == null ? null : message.getEventId(),
                                message == null ? null : message.getWebhookEventId(),
                                message == null ? null : message.getZipFileName(),
                                message == null ? null : message.getFileName(),
                                message == null ? null : message.getAbsolutePath(),
                                payload,
                                errorCode,
                                safeDetail,
                                Math.max(1, attemptCount)));
        log.error(
                "Recorded feed DLQ errorCode={} clientId={} path={} detail={}",
                errorCode,
                message == null ? null : message.getClientId(),
                message == null ? null : message.getAbsolutePath(),
                safeDetail);
    }

    public void recordPoison(FeedFileMessage message, Throwable failure, int attemptCount) {
        record(
                message,
                readClientPayload(message),
                FeedFailureClassifier.errorCode(failure),
                failure.getMessage(),
                attemptCount);
    }

    private static String readClientPayload(FeedFileMessage message) {
        if (message == null
                || message.getAbsolutePath() == null
                || message.getAbsolutePath().isBlank()) {
            return null;
        }
        try {
            return Files.readString(Path.of(message.getAbsolutePath()), StandardCharsets.UTF_8);
        } catch (Exception ignored) {
            return null;
        }
    }

    private static String truncate(String value, int max) {
        if (value.length() <= max) {
            return value;
        }
        return value.substring(0, max);
    }
}
