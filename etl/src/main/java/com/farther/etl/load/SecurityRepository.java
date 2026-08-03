package com.farther.etl.load;

import com.farther.etl.versioning.LiveSecurity;
import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class SecurityRepository {

    private final JdbcTemplate jdbc;

    public Optional<LiveSecurity> findLiveByCusipAndTicker(String cusip, String ticker) {
        var rows =
                jdbc.query(
                        """
                SELECT security_id, version_number
                FROM portfolio.security
                WHERE cusip = ? AND ticker = ? AND "out" = ?
                """,
                        (rs, i) ->
                                new LiveSecurity(
                                        rs.getLong("security_id"), rs.getInt("version_number")),
                        cusip,
                        ticker,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    public long nextSecurityId() {
        Long id = jdbc.queryForObject("SELECT nextval('portfolio.security_id_seq')", Long.class);
        if (id == null) {
            throw new IllegalStateException("security_id_seq returned null");
        }
        return id;
    }

    public void closeCurrent(long securityId, int versionNumber, Instant out) {
        int updated =
                jdbc.update(
                        """
                UPDATE portfolio.security
                SET "out" = ?
                WHERE security_id = ? AND version_number = ? AND "out" = ?
                """,
                        Timestamp.from(out),
                        securityId,
                        versionNumber,
                        Timestamp.from(Versioning.CURRENT_OUT));
        if (updated != 1) {
            throw new ConcurrentVersionException(
                    "Failed to close security " + securityId + " v" + versionNumber);
        }
    }

    public void insert(
            long securityId,
            int versionNumber,
            String ticker,
            String cusip,
            String description,
            String assetClass,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.security
                    (security_id, version_number, ticker, cusip, description, asset_class,
                     event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                securityId,
                versionNumber,
                ticker,
                cusip,
                description,
                assetClass,
                Timestamp.from(eventTimestamp),
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
