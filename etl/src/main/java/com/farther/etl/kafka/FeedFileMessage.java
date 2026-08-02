package com.farther.etl.kafka;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import lombok.Data;

@Data
@JsonIgnoreProperties(ignoreUnknown = true)
public class FeedFileMessage {

    private Long id;

    @JsonProperty("webhook_event_id")
    private Long webhookEventId;

    @JsonProperty("event_id")
    private String eventId;

    @JsonProperty("zip_file_name")
    private String zipFileName;

    @JsonProperty("file_name")
    private String fileName;

    @JsonProperty("client_id")
    private String clientId;

    @JsonProperty("absolute_path")
    private String absolutePath;

    @JsonProperty("recorded_at")
    private Object recordedAt;
}
