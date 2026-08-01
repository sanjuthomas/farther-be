package com.farther.ingest.webhook;

final class ChecksumMismatchException extends FeedVerificationException {

    ChecksumMismatchException(String eventId, String expected, String actual) {
        super(
                eventId,
                "rejected",
                "Checksum mismatch: expected=" + expected + " computed=" + actual);
    }
}
