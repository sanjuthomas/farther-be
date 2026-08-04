package com.farther.etl.outbox;

import com.farther.etl.feed.FeedFileMessage;
import java.time.Instant;

/** Unprocessed {@code ops.feed_file} row claimed by an ETL replica for load. */
public record FeedFileOutboxRow(
        long id,
        long webhookEventId,
        String eventId,
        String zipFileName,
        String fileName,
        String clientId,
        String absolutePath,
        Instant webhookRecordedAt,
        Instant feedFileRecordedAt) {

    public FeedFileMessage toMessage() {
        FeedFileMessage message = new FeedFileMessage();
        message.setId(id);
        message.setWebhookEventId(webhookEventId);
        message.setEventId(eventId);
        message.setZipFileName(zipFileName);
        message.setFileName(fileName);
        message.setClientId(clientId);
        message.setAbsolutePath(absolutePath);
        return message;
    }
}
