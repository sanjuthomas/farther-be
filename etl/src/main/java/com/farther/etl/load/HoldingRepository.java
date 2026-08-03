package com.farther.etl.load;

import com.farther.etl.versioning.LiveHolding;
import com.farther.etl.versioning.LiveVersion;
import com.farther.etl.versioning.Versioning;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class HoldingRepository {

    private final JdbcTemplate jdbc;

    public Optional<LiveVersion> findLive(String accountId, long securityId) {
        var rows =
                jdbc.query(
                        """
                SELECT version_number
                FROM portfolio.holding
                WHERE account_id = ? AND security_id = ? AND "out" = ?
                """,
                        (rs, i) -> new LiveVersion(rs.getInt("version_number")),
                        accountId,
                        securityId,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    public List<LiveHolding> findLiveByAccount(String accountId) {
        return jdbc.query(
                """
                SELECT security_id, version_number
                FROM portfolio.holding
                WHERE account_id = ? AND "out" = ?
                """,
                (rs, i) -> new LiveHolding(rs.getLong("security_id"), rs.getInt("version_number")),
                accountId,
                Timestamp.from(Versioning.CURRENT_OUT));
    }

    /** Highest version for the business key, including closed rows (for re-add after sell-off). */
    public Optional<Integer> findMaxVersion(String accountId, long securityId) {
        Integer max =
                jdbc.query(
                        """
                SELECT MAX(version_number) AS max_version
                FROM portfolio.holding
                WHERE account_id = ? AND security_id = ?
                """,
                        rs -> rs.next() ? (Integer) rs.getObject("max_version") : null,
                        accountId,
                        securityId);
        return Optional.ofNullable(max);
    }

    public void closeCurrent(String accountId, long securityId, int versionNumber, Instant out) {
        int updated =
                jdbc.update(
                        """
                UPDATE portfolio.holding
                SET "out" = ?
                WHERE account_id = ? AND security_id = ? AND version_number = ? AND "out" = ?
                """,
                        Timestamp.from(out),
                        accountId,
                        securityId,
                        versionNumber,
                        Timestamp.from(Versioning.CURRENT_OUT));
        if (updated != 1) {
            throw new ConcurrentVersionException(
                    "Failed to close holding "
                            + accountId
                            + "/"
                            + securityId
                            + " v"
                            + versionNumber);
        }
    }

    public void insert(
            String accountId,
            long securityId,
            int versionNumber,
            BigDecimal quantity,
            BigDecimal costBasis,
            BigDecimal marketValue,
            BigDecimal price,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.holding
                    (account_id, security_id, version_number, quantity, cost_basis, market_value,
                     price, event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                accountId,
                securityId,
                versionNumber,
                quantity,
                costBasis,
                marketValue,
                price,
                Timestamp.from(eventTimestamp),
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
