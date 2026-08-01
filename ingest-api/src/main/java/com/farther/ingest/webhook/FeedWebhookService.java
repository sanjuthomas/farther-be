package com.farther.ingest.webhook;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

@Service
public class FeedWebhookService {

    private static final Logger log = LoggerFactory.getLogger(FeedWebhookService.class);

    public FeedArrivedResponse accept(FeedArrivedRequest request) {
        log.info(
                "Accepted feed webhook eventId={} eventType={} occurredAt={} source={} absolutePath={} checksumAlgorithm={} checksum={}",
                request.eventId(),
                request.eventType(),
                request.occurredAt(),
                request.source(),
                request.feed().absolutePath(),
                request.feed().checksumAlgorithm(),
                request.feed().checksum());
        return new FeedArrivedResponse(request.eventId(), "accepted");
    }
}
