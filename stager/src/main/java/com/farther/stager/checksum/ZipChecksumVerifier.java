package com.farther.stager.checksum;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import org.springframework.stereotype.Component;

@Component
public class ZipChecksumVerifier {

    private static final String SHA_256 = "SHA-256";

    public void verify(Path zipFile, String expectedChecksum, String algorithm) throws IOException {
        if (expectedChecksum == null || expectedChecksum.isBlank()) {
            throw new IOException("Missing stored checksum for zip: " + zipFile);
        }
        if (algorithm == null || !SHA_256.equalsIgnoreCase(algorithm.trim())) {
            throw new IOException("Unsupported checksum algorithm at stage time: " + algorithm);
        }
        String computed = sha256Hex(zipFile);
        if (!computed.equalsIgnoreCase(expectedChecksum.trim())) {
            throw new IOException(
                    "Checksum mismatch at stage time for "
                            + zipFile
                            + " expected="
                            + expectedChecksum
                            + " computed="
                            + computed);
        }
    }

    static String sha256Hex(Path path) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance(SHA_256);
            try (InputStream input = Files.newInputStream(path)) {
                byte[] buffer = new byte[8192];
                int read;
                while ((read = input.read(buffer)) != -1) {
                    digest.update(buffer, 0, read);
                }
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("JVM does not support " + SHA_256, ex);
        }
    }
}
