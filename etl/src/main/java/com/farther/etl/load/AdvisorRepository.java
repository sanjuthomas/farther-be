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

    public void insert(String advisorId, int versionNumber, Instant eventTimestamp, Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.advisor
                    (advisor_id, version_number, event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?)
                """,
                advisorId,
                versionNumber,
                Timestamp.from(eventTimestamp),
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
