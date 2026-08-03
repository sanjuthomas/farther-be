package com.farther.ingest.ops;

import com.farther.ingest.webhook.FeedArrivedRequest;

public interface WebhookEventRepository {

    /**
     * Persists an accepted webhook after checksum verification. Must complete successfully before
     * the API returns 202.
     */
    void saveAccepted(FeedArrivedRequest request);
}
