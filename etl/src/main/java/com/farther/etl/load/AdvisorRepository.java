package com.farther.etl.load;

import com.farther.etl.versioning.LiveVersion;
import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class AdvisorRepository {

    private final JdbcTemplate jdbc;

    public Optional<LiveVersion> findLive(String advisorId) {
        var rows =
                jdbc.query(
                        """
                SELECT version_number
                FROM portfolio.advisor
                WHERE advisor_id = ? AND "out" = ?
                """,
                        (rs, i) -> new LiveVersion(rs.getInt("version_number")),
                        advisorId,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    public void closeCurrent(String advisorId, int versionNumber, Instant out) {
        int updated =
                jdbc.update(
                        """
                UPDATE portfolio.advisor
                SET "out" = ?
                WHERE advisor_id = ? AND version_number = ? AND "out" = ?
                """,
                        Timestamp.from(out),
                        advisorId,
                        versionNumber,
                        Timestamp.from(Versioning.CURRENT_OUT));
        if (updated != 1) {
            throw new ConcurrentVersionException(
                    "Failed to close advisor " + advisorId + " v" + versionNumber);
        }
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
