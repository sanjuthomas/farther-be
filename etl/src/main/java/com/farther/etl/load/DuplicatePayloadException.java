package com.farther.etl.load;

/** Identical client JSON payload was already applied (ops.feed_payload_applied unique checksum). */
public final class DuplicatePayloadException extends RuntimeException {

    private final String checksum;
    private final String fileName;

    public DuplicatePayloadException(String checksum, String fileName, Throwable cause) {
        super(
                "Duplicate payload checksum="
                        + checksum
                        + (fileName == null || fileName.isBlank() ? "" : " fileName=" + fileName),
                cause);
        this.checksum = checksum;
        this.fileName = fileName;
    }

    public String getChecksum() {
        return checksum;
    }

    public String getFileName() {
        return fileName;
    }
}
