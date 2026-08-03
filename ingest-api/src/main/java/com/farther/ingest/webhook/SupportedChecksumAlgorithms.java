package com.farther.ingest.webhook;

import java.util.Locale;
import java.util.Set;

public final class SupportedChecksumAlgorithms {

    public static final String SHA_256 = "SHA-256";
    public static final Set<String> ACCEPTED = Set.of(SHA_256);

    private SupportedChecksumAlgorithms() {}

    public static boolean isSupported(String algorithm) {
        return algorithm != null && ACCEPTED.contains(normalize(algorithm));
    }

    public static String normalize(String algorithm) {
        return algorithm.trim().toUpperCase(Locale.ROOT);
    }

    public static String acceptedValuesDescription() {
        return String.join(", ", ACCEPTED.stream().sorted().toList());
    }

    public static String unsupportedMessage(String algorithm) {
        return "Unsupported checksum algorithm '"
                + algorithm
                + "'. Accepted values: "
                + acceptedValuesDescription();
    }
}
