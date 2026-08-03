package com.farther.etl.dlq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.kafka.FeedFileMessage;
import java.nio.file.Files;
import java.nio.file.Path;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.TransactionStatus;
import org.springframework.transaction.support.SimpleTransactionStatus;
import tools.jackson.databind.json.JsonMapper;

class FeedDlqServiceTest {

    private final FeedDlqRepository repository = Mockito.mock(FeedDlqRepository.class);
    private final PlatformTransactionManager txManager =
            Mockito.mock(PlatformTransactionManager.class);
    private final JsonMapper objectMapper = JsonMapper.shared();
    private FeedDlqService service;

    @BeforeEach
    void setUp() {
        when(txManager.getTransaction(any(TransactionDefinition.class)))
                .thenReturn(new SimpleTransactionStatus());
        doAnswer(invocation -> null).when(txManager).commit(any(TransactionStatus.class));
        service = new FeedDlqService(repository, txManager, objectMapper);
    }

    @Test
    void recordInsertsViaOpsTransaction(@TempDir Path tempDir) throws Exception {
        Path payloadFile = tempDir.resolve("CLT-1.json");
        Files.writeString(payloadFile, "{\"client_id\":\"CLT-1\"}");

        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("CLT-1");
        message.setEventId("evt-1");
        message.setWebhookEventId(7L);
        message.setZipFileName("feed.zip");
        message.setFileName("CLT-1.json");
        message.setAbsolutePath(payloadFile.toString());

        service.record(
                message,
                Files.readString(payloadFile),
                FeedErrorCode.TOTAL_VALUE,
                "total_value mismatch",
                "portfolio",
                1,
                55L,
                2);

        verify(repository)
                .insert(
                        eq("CLT-1"),
                        eq("evt-1"),
                        eq(7L),
                        eq("feed.zip"),
                        eq("CLT-1.json"),
                        eq(payloadFile.toString()),
                        eq("{\"client_id\":\"CLT-1\"}"),
                        eq(FeedErrorCode.TOTAL_VALUE),
                        eq("total_value mismatch"),
                        eq("portfolio"),
                        eq(1),
                        eq(55L),
                        eq(2));
    }

    @Test
    void recordUsesErrorCodeWhenDetailBlankAndClampsAttemptCount() {
        service.record(null, null, FeedErrorCode.UNKNOWN, "  ", null, null, null, 0);

        verify(repository)
                .insert(
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(FeedErrorCode.UNKNOWN),
                        eq("UNKNOWN"),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(1));
    }

    @Test
    void recordTruncatesLongDetail() {
        String longDetail = "x".repeat(5000);
        service.record(null, null, FeedErrorCode.UNKNOWN, longDetail, "t", 0, 1L, 1);

        ArgumentCaptor<String> detail = ArgumentCaptor.forClass(String.class);
        verify(repository)
                .insert(
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(FeedErrorCode.UNKNOWN),
                        detail.capture(),
                        eq("t"),
                        eq(0),
                        eq(1L),
                        eq(1));
        assertThat(detail.getValue()).hasSize(4000);
    }

    @Test
    void recordKeepsDetailAtExactTruncateBoundary() {
        String exact = "x".repeat(4000);
        service.record(null, null, FeedErrorCode.UNKNOWN, exact, "t", 0, 1L, 1);

        ArgumentCaptor<String> detail = ArgumentCaptor.forClass(String.class);
        verify(repository)
                .insert(
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(FeedErrorCode.UNKNOWN),
                        detail.capture(),
                        eq("t"),
                        eq(0),
                        eq(1L),
                        eq(1));
        assertThat(detail.getValue()).isSameAs(exact);
    }

    @Test
    void recordPoisonReadsClientPayload(@TempDir Path tempDir) throws Exception {
        Path payloadFile = tempDir.resolve("CLT-1.json");
        Files.writeString(payloadFile, "{\"bad\":true}");

        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("CLT-1");
        message.setAbsolutePath(payloadFile.toString());
        ConsumerRecord<String, String> record =
                new ConsumerRecord<>("portfolio", 3, 99L, "CLT-1", "{}");

        service.recordPoison(
                message,
                new PoisonFeedException(FeedErrorCode.MALFORMED_JSON, "parse failed"),
                record,
                1);

        verify(repository)
                .insert(
                        eq("CLT-1"),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(payloadFile.toString()),
                        eq("{\"bad\":true}"),
                        eq(FeedErrorCode.MALFORMED_JSON),
                        eq("parse failed"),
                        eq("portfolio"),
                        eq(3),
                        eq(99L),
                        eq(1));
    }

    @Test
    void recordFromKafkaRecordFallsBackToKafkaValueWhenPathMissing() {
        ConsumerRecord<String, String> record =
                new ConsumerRecord<>(
                        "portfolio",
                        0,
                        1L,
                        "CLT-1",
                        "{\"client_id\":\"CLT-1\",\"absolute_path\":\"\"}");

        service.recordFromKafkaRecord(record, new IllegalStateException("boom"), 4);

        verify(repository)
                .insert(
                        eq("CLT-1"),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(""),
                        eq("{\"client_id\":\"CLT-1\",\"absolute_path\":\"\"}"),
                        eq(FeedErrorCode.UNKNOWN),
                        eq("boom"),
                        eq("portfolio"),
                        eq(0),
                        eq(1L),
                        eq(4));
    }

    @Test
    void recordFromKafkaRecordHandlesUnparseableCoordinates() {
        ConsumerRecord<String, String> record =
                new ConsumerRecord<>("portfolio", 1, 2L, null, "not-json");

        service.recordFromKafkaRecord(
                record, new IllegalArgumentException("client_id is required"), 1);

        verify(repository)
                .insert(
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq("not-json"),
                        eq(FeedErrorCode.MISSING_FIELD),
                        eq("client_id is required"),
                        eq("portfolio"),
                        eq(1),
                        eq(2L),
                        eq(1));
    }

    @Test
    void recordPoisonWithMissingPathSkipsPayloadRead() {
        FeedFileMessage message = new FeedFileMessage();
        message.setClientId("CLT-1");
        message.setAbsolutePath("/does/not/exist.json");

        service.recordPoison(
                message,
                new PoisonFeedException(FeedErrorCode.STAGING_FILE_MISSING, "gone"),
                null,
                1);

        verify(repository)
                .insert(
                        eq("CLT-1"),
                        isNull(),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq("/does/not/exist.json"),
                        isNull(),
                        eq(FeedErrorCode.STAGING_FILE_MISSING),
                        eq("gone"),
                        isNull(),
                        isNull(),
                        isNull(),
                        eq(1));
    }
}
