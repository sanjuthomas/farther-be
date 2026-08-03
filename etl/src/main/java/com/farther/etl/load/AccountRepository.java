package com.farther.etl.load;

import com.farther.etl.versioning.CurrentVersion;
import com.farther.etl.versioning.Versioning;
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
public class AccountRepository {

    private final JdbcTemplate jdbc;

    public Optional<CurrentVersion> findCurrent(String accountId) {
        var rows = jdbc.query(
                """
                SELECT version_number
                FROM portfolio.account
                WHERE account_id = ? AND "out" = ?
                """,
                (rs, i) -> new CurrentVersion(rs.getInt("version_number")),
                accountId,
                Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    public void closeCurrent(String accountId, int versionNumber, Instant out) {
        int updated = jdbc.update(
                """
                UPDATE portfolio.account
                SET "out" = ?
                WHERE account_id = ? AND version_number = ? AND "out" = ?
                """,
                Timestamp.from(out),
                accountId,
                versionNumber,
                Timestamp.from(Versioning.CURRENT_OUT));
        if (updated != 1) {
            throw new ConcurrentVersionException(
                    "Failed to close account " + accountId + " v" + versionNumber);
        }
    }

    public void insert(
            String accountId,
            String clientId,
            int versionNumber,
            String accountType,
            String custodian,
            LocalDate openedDate,
            String status,
            BigDecimal cashBalance,
            BigDecimal totalValue,
            LocalDate asOfDate,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.account
                    (account_id, client_id, version_number, account_type, custodian, opened_date,
                     status, cash_balance, total_value, as_of_date, event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?, ?, ?::portfolio.account_status, ?, ?, ?, ?, ?, ?)
                """,
                accountId,
                clientId,
                versionNumber,
                accountType,
                custodian,
                Date.valueOf(openedDate),
                status,
                cashBalance,
                totalValue,
                Date.valueOf(asOfDate),
                Timestamp.from(eventTimestamp),
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
