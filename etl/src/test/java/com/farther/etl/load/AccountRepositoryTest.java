package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.CurrentVersion;
import com.farther.etl.versioning.Versioning;
import java.math.BigDecimal;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class AccountRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final AccountRepository repository = new AccountRepository(jdbc);

    @Test
    void findCurrentAndClose() {
        when(jdbc.query(contains("FROM portfolio.account"), ArgumentMatchers.<RowMapper<CurrentVersion>>any(), any(), any()))
                .thenReturn(List.of(new CurrentVersion(3)));
        assertThat(repository.findCurrent("ACC-1")).contains(new CurrentVersion(3));

        when(jdbc.update(contains("UPDATE portfolio.account"), any(), any(), any(), any())).thenReturn(1);
        repository.closeCurrent("ACC-1", 3, Instant.parse("2026-08-02T12:00:00Z"));

        when(jdbc.update(contains("UPDATE portfolio.account"), any(), any(), any(), any())).thenReturn(0);
        assertThatThrownBy(() -> repository.closeCurrent("ACC-1", 3, Instant.now()))
                .isInstanceOf(ConcurrentVersionException.class);
    }

    @Test
    void insertWritesAccount() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(contains("INSERT INTO portfolio.account"), any(), any(), any(), any(), any(), any(), any(), any(), any(), any(), any(), any(), any()))
                .thenReturn(1);

        repository.insert(
                "ACC-1",
                "CLT-1",
                1,
                "INDIVIDUAL",
                "Apex",
                LocalDate.of(2023, 3, 15),
                "ACTIVE",
                new BigDecimal("1000"),
                new BigDecimal("2000"),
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
                        eq(new BigDecimal("1000")),
                        eq(new BigDecimal("2000")),
                        eq(Date.valueOf(LocalDate.of(2025, 3, 2))),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }
}
