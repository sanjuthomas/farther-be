package com.farther.ingest.ops;

import com.farther.ingest.webhook.FeedArrivedRequest;
import java.util.Optional;

public interface WebhookEventRepository {

    /**
     * Persists an accepted webhook after checksum verification. Must complete successfully before
     * the API returns 202.
     */
    void saveAccepted(FeedArrivedRequest request);

    /** Absolute path previously registered for this event_id, if any. */
    Optional<String> findAbsolutePathByEventId(String eventId);
}
