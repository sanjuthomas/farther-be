package com.farther.etl.dlq;

/**
 * Permanent feed/data failure: do not retry endlessly; record {@code ops.feed_dlq} then ack.
 */
public class PoisonFeedException extends RuntimeException {

    private final FeedErrorCode errorCode;

    public PoisonFeedException(FeedErrorCode errorCode, String detail) {
        super(detail);
        this.errorCode = errorCode;
    }

    public PoisonFeedException(FeedErrorCode errorCode, String detail, Throwable cause) {
        super(detail, cause);
        this.errorCode = errorCode;
    }

    public FeedErrorCode getErrorCode() {
        return errorCode;
    }
}
