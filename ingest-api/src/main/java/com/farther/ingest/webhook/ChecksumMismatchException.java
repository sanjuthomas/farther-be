package com.farther.ingest.webhook;

final class ChecksumMismatchException extends FeedVerificationException {

    ChecksumMismatchException(String eventId, String expected, String actual) {
        super(
                eventId,
                "Checksum mismatch: expected=" + expected + " computed=" + actual);
    }
}
