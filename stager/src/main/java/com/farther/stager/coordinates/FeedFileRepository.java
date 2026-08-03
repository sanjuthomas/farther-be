package com.farther.stager.coordinates;

import com.farther.stager.unzip.StagedFile;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedFileRepository {

    private static final String INSERT_IGNORE =
            """
            INSERT INTO ops.feed_file (
                webhook_event_id,
                event_id,
                zip_file_name,
                file_name,
                client_id,
                absolute_path
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (zip_file_name, file_name) DO NOTHING
            """;

    private final JdbcTemplate jdbcTemplate;

    public FeedFileRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Inserts coordinates for extracted files. Retries are idempotent on (zip_file_name,
     * file_name).
     *
     * @return number of rows actually inserted
     */
    public int saveAll(long webhookEventId, String eventId, List<StagedFile> files) {
        int inserted = 0;
        for (StagedFile file : files) {
            inserted +=
                    jdbcTemplate.update(
                            INSERT_IGNORE,
                            webhookEventId,
                            eventId,
                            file.zipFileName(),
                            file.fileName(),
                            file.clientId(),
                            file.absolutePath().toString());
        }
        return inserted;
    }
}
