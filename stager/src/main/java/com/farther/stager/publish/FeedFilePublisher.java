package com.farther.stager.publish;

import com.farther.stager.config.StagerProperties;
import java.util.List;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Claimed outbox publisher: lock unpublished feed_file rows (SKIP LOCKED), produce to Kafka, then
 * set published_at in the same TX. Safe under concurrent stager replicas — no Connect
 * incrementing-id gaps.
 */
@Component
public class FeedFilePublisher {

    private static final Logger log = LoggerFactory.getLogger(FeedFilePublisher.class);
    private static final long PRODUCE_TIMEOUT_SECONDS = 15L;

    private final FeedFileOutboxRepository outboxRepository;
    private final KafkaTemplate<String, String> kafkaTemplate;
    private final StagerProperties properties;
    private final TransactionTemplate transactionTemplate;

    public FeedFilePublisher(
            FeedFileOutboxRepository outboxRepository,
            KafkaTemplate<String, String> kafkaTemplate,
            StagerProperties properties,
            PlatformTransactionManager transactionManager) {
        this.outboxRepository = outboxRepository;
        this.kafkaTemplate = kafkaTemplate;
        this.properties = properties;
        this.transactionTemplate = new TransactionTemplate(transactionManager);
    }

    @Scheduled(fixedDelayString = "${stager.publish-fixed-delay-ms:1000}")
    public void publishUnpublished() {
        Integer published =
                transactionTemplate.execute(
                        status -> {
                            List<FeedFileOutboxRow> rows =
                                    outboxRepository.lockNextUnpublished(
                                            properties.publishBatchSize());
                            if (rows.isEmpty()) {
                                return 0;
                            }
                            for (FeedFileOutboxRow row : rows) {
                                produce(row);
                                outboxRepository.markPublished(row.id());
                            }
                            return rows.size();
                        });
        if (published != null && published > 0) {
            log.info(
                    "Published {} feed_file row(s) to topic={}",
                    published,
                    properties.kafkaTopic());
        }
    }

    private void produce(FeedFileOutboxRow row) {
        try {
            String payload = toJson(row);
            kafkaTemplate
                    .send(properties.kafkaTopic(), row.clientId(), payload)
                    .get(PRODUCE_TIMEOUT_SECONDS, TimeUnit.SECONDS);
        } catch (Exception ex) {
            throw new IllegalStateException(
                    "Failed to produce feed_file id=" + row.id() + " clientId=" + row.clientId(),
                    ex);
        }
    }

    static String toJson(FeedFileOutboxRow row) {
        StringBuilder sb = new StringBuilder(256);
        sb.append('{');
        appendLong(sb, "id", row.id(), true);
        appendLong(sb, "webhook_event_id", row.webhookEventId(), false);
        appendString(sb, "event_id", row.eventId());
        appendString(sb, "zip_file_name", row.zipFileName());
        appendString(sb, "file_name", row.fileName());
        appendString(sb, "client_id", row.clientId());
        appendString(sb, "absolute_path", row.absolutePath());
        if (row.recordedAt() != null) {
            appendString(sb, "recorded_at", row.recordedAt().toString());
        }
        sb.append('}');
        return sb.toString();
    }

    private static void appendLong(StringBuilder sb, String field, long value, boolean first) {
        if (!first) {
            sb.append(',');
        }
        sb.append('"').append(field).append('"').append(':').append(value);
    }

    private static void appendString(StringBuilder sb, String field, String value) {
        sb.append(',');
        sb.append('"').append(field).append('"').append(':');
        sb.append('"').append(jsonEscape(value)).append('"');
    }

    private static String jsonEscape(String value) {
        if (value == null) {
            return "";
        }
        return value.replace("\\", "\\\\")
                .replace("\"", "\\\"")
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t");
    }
}
