package com.farther.etl.load;

import com.farther.etl.versioning.LiveAccount;
import com.farther.etl.versioning.LiveClientAccount;
import com.farther.etl.versioning.Versioning;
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

    public Optional<LiveAccount> findLive(String accountId) {
        var rows =
                jdbc.query(
                        """
                SELECT version_number, client_id, account_type, custodian, opened_date, status::text AS status
                FROM portfolio.account
                WHERE account_id = ? AND "out" = ?
                """,
                        (rs, i) ->
                                new LiveAccount(
                                        rs.getInt("version_number"),
                                        rs.getString("client_id"),
                                        rs.getString("account_type"),
                                        rs.getString("custodian"),
                                        rs.getDate("opened_date").toLocalDate(),
                                        rs.getString("status")),
                        accountId,
                        Timestamp.from(Versioning.CURRENT_OUT));
        return rows.stream().findFirst();
    }

    /**
     * Live non-{@code CLOSED} accounts for a client. Used to enforce all-or-nothing account
     * coverage on each client feed.
     */
    public List<LiveClientAccount> findLiveNonClosedByClientId(String clientId) {
        return jdbc.query(
                """
                SELECT account_id, status::text AS status
                FROM portfolio.account
                WHERE client_id = ?
                  AND "out" = ?
                  AND status <> 'CLOSED'::portfolio.account_status
                ORDER BY account_id
                """,
                (rs, i) ->
                        new LiveClientAccount(rs.getString("account_id"), rs.getString("status")),
                clientId,
                Timestamp.from(Versioning.CURRENT_OUT));
    }

    public void closeCurrent(String accountId, int versionNumber, Instant out) {
        int updated =
                jdbc.update(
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
            LocalDate asOfDate,
            Instant eventTimestamp,
            Instant in) {
        jdbc.update(
                """
                INSERT INTO portfolio.account
                    (account_id, client_id, version_number, account_type, custodian, opened_date,
                     status, as_of_date, event_timestamp, "in", "out")
                VALUES (?, ?, ?, ?, ?, ?, ?::portfolio.account_status, ?, ?, ?, ?)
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
                Timestamp.from(in),
                Timestamp.from(Versioning.CURRENT_OUT));
    }
}
