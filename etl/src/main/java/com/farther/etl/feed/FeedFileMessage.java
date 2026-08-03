package com.farther.etl.feed;

import lombok.Data;

/** Coordinates for a staged feed file (from {@code ops.feed_file}). */
@Data
public class FeedFileMessage {

    private Long id;
    private Long webhookEventId;
    private String eventId;
    private String zipFileName;
    private String fileName;
    private String clientId;
    private String absolutePath;
    private Object recordedAt;
}
