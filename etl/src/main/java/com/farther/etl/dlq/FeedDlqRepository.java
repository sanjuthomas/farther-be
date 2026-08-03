package com.farther.etl.dlq;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedDlqRepository {

    private final JdbcTemplate opsJdbcTemplate;

    public FeedDlqRepository(@Qualifier("opsJdbcTemplate") JdbcTemplate opsJdbcTemplate) {
        this.opsJdbcTemplate = opsJdbcTemplate;
    }

    public void insert(
            String clientId,
            String eventId,
            Long webhookEventId,
            String zipFileName,
            String fileName,
            String absolutePath,
            String payload,
            FeedErrorCode errorCode,
            String detail,
            String kafkaTopic,
            Integer kafkaPartition,
            Long kafkaOffset,
            int attemptCount) {
        opsJdbcTemplate.update(
                """
                INSERT INTO ops.feed_dlq
                    (client_id, event_id, webhook_event_id, zip_file_name, file_name, absolute_path,
                     payload, error_code, detail, kafka_topic, kafka_partition, kafka_offset, attempt_count)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                clientId,
                eventId,
                webhookEventId,
                zipFileName,
                fileName,
                absolutePath,
                payload,
                errorCode.name(),
                detail,
                kafkaTopic,
                kafkaPartition,
                kafkaOffset,
                attemptCount);
    }
}
