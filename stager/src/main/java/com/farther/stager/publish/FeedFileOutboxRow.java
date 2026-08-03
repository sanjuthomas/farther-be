package com.farther.stager.publish;

import java.time.OffsetDateTime;

/** Unpublished ops.feed_file row claimed for Kafka produce. */
public record FeedFileOutboxRow(
        long id,
        long webhookEventId,
        String eventId,
        String zipFileName,
        String fileName,
        String clientId,
        String absolutePath,
        OffsetDateTime recordedAt) {}
