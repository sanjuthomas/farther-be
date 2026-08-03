package com.farther.etl.load;

import com.farther.etl.versioning.LiveClient;
import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class ClientRepository {

    private final JdbcTemplate jdbc;

    public Optional<LiveClient> findLive(String clientId) {
        var rows =
                jdbc.query(
                        """
                SELECT version_number, first_name, last_name, email, advisor_id
                FROM portfolio.client
                WHERE client_id = ? AND "out" = ?
                """,
                        (rs, i) ->
                                new LiveClient(
                                        rs.getInt("version_number"),
                                        rs.getString("first_name"),
                                        rs.getString("last_name"),
                                        rs.getString("email"),
                                        rs.getString("advisor_id")),
                        clientId,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    public void closeCurrent(String clientId, int versionNumber, Instant out) {
        int updated =
                jdbc.update(
                        """
                UPDATE portfolio.client
                SET "out" = ?
                WHERE client_id = ? AND version_number = ? AND "out" = ?
                """,
                        Timestamp.from(out),
                        clientId,
                        versionNumber,
                        Timestamp.from(Versioning.CURRENT_OUT));
        if (updated != 1) {
            throw new ConcurrentVersionException(
                    "Failed to close client " + clientId + " v" + versionNumber);
        }
    }

    public void insert(
            String clientId,
            int versionNumber,
            String firstName,
            String lastName,
            String email,
            String advisorId,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.client
                    (client_id, version_number, first_name, last_name, email, advisor_id,
                     event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                clientId,
                versionNumber,
                firstName,
                lastName,
                email,
                advisorId,
                Timestamp.from(eventTimestamp),
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
