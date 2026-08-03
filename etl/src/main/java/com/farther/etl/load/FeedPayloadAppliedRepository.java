package com.farther.etl.load;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class FeedPayloadAppliedRepository {

    public static final String ALGORITHM_SHA_256 = "SHA-256";

    private final JdbcTemplate jdbcTemplate;

    public FeedPayloadAppliedRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * Records that this payload checksum has been (or is being) applied. Call inside the load TX
     * before portfolio writes. Throws {@link DuplicateKeyException} when the checksum already
     * exists.
     */
    public void insert(
            String checksum,
            Long feedFileId,
            String clientId,
            String fileName,
            String absolutePath) {
        jdbcTemplate.update(
                """
                INSERT INTO ops.feed_payload_applied
                    (checksum, checksum_algorithm, feed_file_id, client_id, file_name, absolute_path)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                checksum,
                ALGORITHM_SHA_256,
                feedFileId,
                clientId,
                fileName,
                absolutePath);
    }
}
