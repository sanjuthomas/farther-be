package com.farther.stager.path;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/** Confines landing zip paths to the configured landing root. */
public final class LandingPathJail {

    private LandingPathJail() {}

    public static Path resolveInside(Path landingRoot, Path candidate) throws IOException {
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
