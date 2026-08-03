package com.farther.ingest.webhook;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/** Confines webhook absolute_path values to the configured landing root. */
final class LandingPathJail {

    private LandingPathJail() {}

    /**
     * Resolves {@code candidate} and ensures it stays under {@code landingRoot} (after normalize /
     * real-path), rejecting symlink escapes and relative walk-outs.
     */
    static Path resolveInside(Path landingRoot, Path candidate) throws IOException {
        Path root = realExisting(landingRoot.toAbsolutePath().normalize());
        Path resolved = realExistingOrAncestor(candidate.toAbsolutePath().normalize());
        if (!resolved.startsWith(root)) {
            throw new IOException("Path escapes landing root " + root + ": " + candidate);
        }
        return resolved;
    }

    private static Path realExisting(Path path) throws IOException {
        return Files.exists(path) ? path.toRealPath() : path;
    }

    /**
     * Real-path nearest existing ancestor, then re-append the missing suffix (macOS /var ↔
     * /private/var).
     */
    private static Path realExistingOrAncestor(Path path) throws IOException {
        if (Files.exists(path)) {
            return path.toRealPath();
        }
        Path current = path;
        Path suffix = Path.of("");
        while (current != null && !Files.exists(current)) {
            Path name = current.getFileName();
            if (name == null) {
                break;
            }
            suffix = Path.of(name.toString()).resolve(suffix);
            current = current.getParent();
        }
        if (current == null || !Files.exists(current)) {
            return path;
        }
        return current.toRealPath().resolve(suffix).normalize();
    }
}
