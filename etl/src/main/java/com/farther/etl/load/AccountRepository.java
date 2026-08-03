package com.farther.etl.load;

import com.farther.etl.versioning.LiveAccount;
import com.farther.etl.versioning.LiveClientAccount;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
import lombok.RequiredArgsConstructor;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
@RequiredArgsConstructor
public class AccountRepository {

    private final JdbcTemplate jdbc;

    /**
     * Latest account version overall (any day) — used for immutable-field checks and "current book"
     * coverage.
     */
    public Optional<LiveAccount> findLatest(String accountId) {
        var rows =
                jdbc.query(
                        """
                SELECT DISTINCT ON (account_id)
                       version_number, client_id, account_type, custodian, opened_date,
                       status::text AS status, as_of_date
                FROM portfolio.account
                WHERE account_id = ?
                ORDER BY account_id, as_of_date DESC, version_number DESC
                """,
                        (rs, i) ->
                                new LiveAccount(
                                        rs.getInt("version_number"),
                                        rs.getString("client_id"),
                                        rs.getString("account_type"),
                                        rs.getString("custodian"),
                                        rs.getDate("opened_date").toLocalDate(),
                                        rs.getString("status"),
                                        rs.getDate("as_of_date").toLocalDate()),
                        accountId);
        return rows.stream().findFirst();
    }

    /**
     * Latest non-{@code CLOSED} account per account_id for a client as of {@code asOfDate}
     * (inclusive). Used to enforce all-or-nothing account coverage on each client feed without
     * comparing against newer days' books.
     */
    public List<LiveClientAccount> findLatestNonClosedByClientId(
            String clientId, LocalDate asOfDate) {
        return jdbc.query(
                """
                SELECT account_id, status
                FROM (
                    SELECT DISTINCT ON (account_id)
                           account_id, status::text AS status
                    FROM portfolio.account
                    WHERE client_id = ?
                      AND as_of_date <= ?
                    ORDER BY account_id, as_of_date DESC, version_number DESC
                ) latest
                WHERE status <> 'CLOSED'
                ORDER BY account_id
                """,
                (rs, i) ->
                        new LiveClientAccount(rs.getString("account_id"), rs.getString("status")),
                clientId,
                Date.valueOf(asOfDate));
    }

    /** Highest version for this account on {@code asOfDate} (same-day corrections). */
    public Optional<Integer> findMaxVersionForDay(String accountId, LocalDate asOfDate) {
        Integer max =
                jdbc.query(
                        """
                SELECT MAX(version_number) AS max_version
                FROM portfolio.account
                WHERE account_id = ? AND as_of_date = ?
                """,
                        rs -> rs.next() ? (Integer) rs.getObject("max_version") : null,
                        accountId,
                        Date.valueOf(asOfDate));
        return Optional.ofNullable(max);
    }

    public void insert(
            String accountId,
            String clientId,
            int versionNumber,
            String accountType,
            String custodian,
            LocalDate openedDate,
            String status,
            LocalDate asOfDate,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.account
                    (account_id, client_id, version_number, account_type, custodian, opened_date,
                     status, as_of_date, event_timestamp, "in")
                VALUES (?, ?, ?, ?, ?, ?, ?::portfolio.account_status, ?, ?, ?)
                """,
                accountId,
                clientId,
                versionNumber,
                accountType,
                custodian,
                Date.valueOf(openedDate),
                status,
                Date.valueOf(asOfDate),
                Timestamp.from(eventTimestamp),
                Timestamp.from(in));
    }
}
