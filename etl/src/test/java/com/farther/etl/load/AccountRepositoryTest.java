package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.LiveAccount;
import com.farther.etl.versioning.LiveClientAccount;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;
import org.springframework.jdbc.core.RowMapper;

class AccountRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final AccountRepository repository = new AccountRepository(jdbc);

    @Test
    void findLatest() {
        LiveAccount current =
                new LiveAccount(
                        3,
                        "CLT-1",
                        "INDIVIDUAL",
                        "Apex",
                        LocalDate.of(2023, 3, 15),
                        "ACTIVE",
                        LocalDate.of(2026, 8, 1));
        when(jdbc.query(
                        contains("DISTINCT ON (account_id)"),
                        ArgumentMatchers.<RowMapper<LiveAccount>>any(),
                        eq("ACC-1")))
                .thenReturn(List.of(current));
        assertThat(repository.findLatest("ACC-1")).contains(current);
    }

    @Test
    void findLatestNonClosedByClientId() {
        LiveClientAccount open = new LiveClientAccount("ACC-1", "ACTIVE");
        LocalDate asOf = LocalDate.of(2026, 8, 1);
        when(jdbc.query(
                        contains("as_of_date <= ?"),
                        ArgumentMatchers.<RowMapper<LiveClientAccount>>any(),
                        eq("CLT-1"),
                        eq(Date.valueOf(asOf))))
                .thenReturn(List.of(open));

        assertThat(repository.findLatestNonClosedByClientId("CLT-1", asOf)).containsExactly(open);
    }

    @Test
    void findMaxVersionForDay() {
        when(jdbc.query(
                        contains("SELECT MAX(version_number)"),
                        ArgumentMatchers.<ResultSetExtractor<Integer>>any(),
                        eq("ACC-1"),
                        eq(Date.valueOf(LocalDate.of(2026, 8, 1)))))
                .thenReturn(2);
        assertThat(repository.findMaxVersionForDay("ACC-1", LocalDate.of(2026, 8, 1))).contains(2);
    }

    @Test
    void insertWritesAccount() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("INSERT INTO portfolio.account"),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(1);

        repository.insert(
                "ACC-1",
                "CLT-1",
                1,
                "INDIVIDUAL",
                "Apex",
                LocalDate.of(2023, 3, 15),
                "ACTIVE",
                LocalDate.of(2025, 3, 2),
                event,
                in);

        verify(jdbc)
                .update(
                        contains("INSERT INTO portfolio.account"),
                        eq("ACC-1"),
                        eq("CLT-1"),
                        eq(1),
                        eq("INDIVIDUAL"),
                        eq("Apex"),
                        eq(Date.valueOf(LocalDate.of(2023, 3, 15))),
                        eq("ACTIVE"),
                        eq(Date.valueOf(LocalDate.of(2025, 3, 2))),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)));
    }
}
