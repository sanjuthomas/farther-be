package com.farther.etl.dlq;

import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedDlqRepository {

    private final JdbcTemplate opsJdbcTemplate;

    public FeedDlqRepository(@Qualifier("opsJdbcTemplate") JdbcTemplate opsJdbcTemplate) {
        this.opsJdbcTemplate = opsJdbcTemplate;
    }

    /**
     * Insert version 1 of a new DLQ case ({@code dlq_id} from sequence, status {@code NEW}, live
     * {@code out}).
     */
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
                    (dlq_id, version_number, status, client_id, event_id, webhook_event_id, zip_file_name,
                     file_name, absolute_path, payload, error_code, detail, kafka_topic, kafka_partition,
                     kafka_offset, attempt_count, "in", "out")
                VALUES
                    (nextval('ops.feed_dlq_dlq_id_seq'), 1, 'NEW'::ops.feed_dlq_status, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                     ?, ?, ?, ?, NOW(), ?)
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
                attemptCount,
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
