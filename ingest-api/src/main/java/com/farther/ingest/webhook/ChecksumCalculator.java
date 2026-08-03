package com.farther.ingest.webhook;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;

final class ChecksumCalculator {

    private ChecksumCalculator() {}

    static String compute(Path path, String checksumAlgorithm) {
        if (!SupportedChecksumAlgorithms.isSupported(checksumAlgorithm)) {
            throw new IllegalArgumentException(
                    SupportedChecksumAlgorithms.unsupportedMessage(checksumAlgorithm));
        }

        try {
            MessageDigest digest = MessageDigest.getInstance(SupportedChecksumAlgorithms.SHA_256);
            try (InputStream input = Files.newInputStream(path)) {
                byte[] buffer = new byte[8192];
                int read;
                while ((read = input.read(buffer)) != -1) {
                    digest.update(buffer, 0, read);
                }
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(
                    "JVM does not support " + SupportedChecksumAlgorithms.SHA_256, ex);
        } catch (IOException ex) {
            throw new FeedFileReadException(path, ex);
        }
    }
}
