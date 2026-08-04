package com.farther.etl.outbox;

/** Values stored on {@code ops.feed_file.terminal_outcome} when {@code processed_at} is set. */
public final class FeedTerminalOutcome {

    public static final String LOADED = "loaded";
    public static final String DUPLICATE_PAYLOAD = "duplicate_payload";
    public static final String POISON = "poison";
    public static final String TRANSIENT_EXHAUSTED = "transient_exhausted";
    public static final String UNKNOWN = "unknown";

    private FeedTerminalOutcome() {}
}
