package com.farther.etl.load;

import java.math.BigDecimal;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class HoldingRepository {

    private final JdbcTemplate jdbc;

    /** Highest version for this holding on {@code asOfDate} (same-day corrections). */
    public Optional<Integer> findMaxVersionForDay(
            String accountId, long securityId, LocalDate asOfDate) {
        Integer max =
                jdbc.query(
                        """
                SELECT MAX(version_number) AS max_version
                FROM portfolio.holding
                WHERE account_id = ? AND security_id = ? AND as_of_date = ?
                """,
                        rs -> rs.next() ? (Integer) rs.getObject("max_version") : null,
                        accountId,
                        securityId,
                        Date.valueOf(asOfDate));
        return Optional.ofNullable(max);
    }

    public void insert(
            String accountId,
            long securityId,
            LocalDate asOfDate,
            int accountVersionNumber,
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
                    (account_id, security_id, as_of_date, account_version_number, version_number,
                     quantity, cost_basis, market_value, price, event_timestamp, "in")
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                accountId,
                securityId,
                Date.valueOf(asOfDate),
                accountVersionNumber,
                versionNumber,
                quantity,
                costBasis,
                marketValue,
                price,
                Timestamp.from(eventTimestamp),
                Timestamp.from(in));
    }
}
