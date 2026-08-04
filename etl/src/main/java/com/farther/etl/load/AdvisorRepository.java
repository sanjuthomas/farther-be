package com.farther.etl.load;

import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class AdvisorRepository {

    private final JdbcTemplate jdbc;

    public boolean existsLive(String advisorId) {
        var rows =
                jdbc.query(
                        """
                SELECT 1
                FROM portfolio.advisor
                WHERE advisor_id = ? AND "out" = ?
                """,
                        (rs, i) -> Boolean.TRUE,
                        advisorId,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return !rows.isEmpty();
    }

    /**
     * Insert a live advisor row. Concurrent first-seen inserts for the same {@code advisor_id}
     * converge via {@code ON CONFLICT DO NOTHING} on {@code advisor_business_out_uq}.
     *
     * @return {@code true} if this call inserted a row; {@code false} if a live row already existed
     */
    public boolean insert(String advisorId, int versionNumber, Instant eventTimestamp, Instant in) {
        int rows =
                jdbc.update(
                        """
                        INSERT INTO portfolio.advisor
                            (advisor_id, version_number, event_timestamp, "in", "out")
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT ON CONSTRAINT advisor_business_out_uq DO NOTHING
                        """,
                        advisorId,
                        versionNumber,
                        Timestamp.from(eventTimestamp),
                        Timestamp.from(in),
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows > 0;
    }
}
