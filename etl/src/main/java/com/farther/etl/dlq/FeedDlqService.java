package com.farther.etl.dlq;

import com.farther.etl.kafka.FeedFileMessage;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import lombok.extern.slf4j.Slf4j;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.ObjectMapper;

@Slf4j
@Service
public class FeedDlqService {

    private final FeedDlqRepository feedDlqRepository;
    private final TransactionTemplate opsTx;
    private final ObjectMapper objectMapper;

    public FeedDlqService(
            FeedDlqRepository feedDlqRepository,
            @Qualifier("opsTransactionManager") PlatformTransactionManager opsTransactionManager,
            ObjectMapper objectMapper) {
        this.feedDlqRepository = feedDlqRepository;
        this.opsTx = new TransactionTemplate(opsTransactionManager);
        this.objectMapper = objectMapper;
    }

    /**
     * Persist a DLQ row. Throws if the insert fails so the caller must not ack the Kafka offset.
     */
    public void record(
            FeedFileMessage message,
            String payload,
            FeedErrorCode errorCode,
            String detail,
            String kafkaTopic,
            Integer kafkaPartition,
            Long kafkaOffset,
            int attemptCount) {
        String safeDetail =
                detail == null || detail.isBlank() ? errorCode.name() : truncate(detail, 4000);
        opsTx.executeWithoutResult(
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
                                kafkaTopic,
                                kafkaPartition,
                                kafkaOffset,
                                Math.max(1, attemptCount)));
        log.error(
                "Recorded feed DLQ errorCode={} clientId={} path={} detail={}",
                errorCode,
                message == null ? null : message.getClientId(),
                message == null ? null : message.getAbsolutePath(),
                safeDetail);
    }

    public void recordPoison(
            FeedFileMessage message,
            Throwable failure,
            ConsumerRecord<?, ?> record,
            int attemptCount) {
        record(
                message,
                readClientPayload(message),
                FeedFailureClassifier.errorCode(failure),
                failure.getMessage(),
                record == null ? null : record.topic(),
                record == null ? null : record.partition(),
                record == null ? null : record.offset(),
                attemptCount);
    }

    public void recordFromKafkaRecord(
            ConsumerRecord<?, ?> record, Exception failure, int attemptCount) {
        FeedFileMessage message = tryParseCoordinates(record);
        String payload = readClientPayload(message);
        if (payload == null && record != null && record.value() != null) {
            payload = String.valueOf(record.value());
        }
        record(
                message,
                payload,
                FeedFailureClassifier.errorCode(failure),
                failure.getMessage(),
                record == null ? null : record.topic(),
                record == null ? null : record.partition(),
                record == null ? null : record.offset(),
                attemptCount);
    }

    private FeedFileMessage tryParseCoordinates(ConsumerRecord<?, ?> record) {
        if (record == null || record.value() == null) {
            return null;
        }
        try {
            return objectMapper.readValue(String.valueOf(record.value()), FeedFileMessage.class);
        } catch (Exception ignored) {
            return null;
        }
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
