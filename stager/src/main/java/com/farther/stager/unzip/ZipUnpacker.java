package com.farther.stager.unzip;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import org.springframework.stereotype.Component;

@Component
public class ZipUnpacker {

    /**
     * Unzips {@code zipFile} into {@code stagingDir}/{zipFileName}/, preserving entry names.
     * Replaces any prior extract directory contents so retries do not keep orphan files.
     */
    public StagingResult unpack(Path zipFile, Path stagingDir) throws IOException {
        if (!Files.isRegularFile(zipFile)) {
            throw new IOException("Zip file not found: " + zipFile);
        }

        String zipFileName = zipFile.getFileName().toString();
        Path extractDir = stagingDir.resolve(zipFileName).normalize();
        if (!extractDir.startsWith(stagingDir.normalize())) {
            throw new IOException("Refusing extract directory outside staging: " + extractDir);
        }
        replaceExtractDirectory(extractDir);

        List<StagedFile> files = new ArrayList<>();
        try (InputStream input = Files.newInputStream(zipFile);
                ZipInputStream zipIn = new ZipInputStream(input)) {
            ZipEntry entry;
            while ((entry = zipIn.getNextEntry()) != null) {
                Path outPath = extractDir.resolve(entry.getName()).normalize();
                if (!outPath.startsWith(extractDir)) {
                    throw new IOException(
                            "Zip entry escapes extract directory: " + entry.getName());
                }
                if (entry.isDirectory()) {
                    Files.createDirectories(outPath);
                } else {
                    if (outPath.getParent() != null) {
                        Files.createDirectories(outPath.getParent());
                    }
                    try (OutputStream out = Files.newOutputStream(outPath)) {
                        zipIn.transferTo(out);
                    }
                    String fileName = entry.getName();
                    files.add(
                            new StagedFile(
                                    zipFileName,
                                    fileName,
                                    clientIdFromFileName(fileName),
                                    outPath));
                }
                zipIn.closeEntry();
            }
        }
        return new StagingResult(extractDir, List.copyOf(files));
    }

    static void replaceExtractDirectory(Path extractDir) throws IOException {
        if (Files.exists(extractDir)) {
            deleteRecursively(extractDir);
        }
        Files.createDirectories(extractDir);
    }

    static void deleteRecursively(Path root) throws IOException {
        Files.walkFileTree(
                root,
                new SimpleFileVisitor<>() {
                    @Override
                    public FileVisitResult visitFile(Path file, BasicFileAttributes attrs)
                            throws IOException {
                        Files.delete(file);
                        return FileVisitResult.CONTINUE;
                    }

                    @Override
                    public FileVisitResult postVisitDirectory(Path dir, IOException exc)
                            throws IOException {
                        if (exc != null) {
                            throw exc;
                        }
                        Files.delete(dir);
                        return FileVisitResult.CONTINUE;
                    }
                });
    }

    static String clientIdFromFileName(String fileName) {
        String base = Path.of(fileName).getFileName().toString();
        int dot = base.lastIndexOf('.');
        return dot > 0 ? base.substring(0, dot) : base;
    }
}
