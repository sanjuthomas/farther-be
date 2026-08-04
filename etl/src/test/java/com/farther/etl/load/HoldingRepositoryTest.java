package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.sql.Date;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDate;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;

class HoldingRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final HoldingRepository repository = new HoldingRepository(jdbc);

    @Test
    void findMaxVersionForDayAndInsert() {
        when(jdbc.query(
                        contains("SELECT MAX(version_number)"),
                        ArgumentMatchers.<ResultSetExtractor<Integer>>any(),
                        eq("ACC-1"),
                        eq(9L),
                        eq(Date.valueOf(LocalDate.of(2026, 8, 1)))))
                .thenReturn(1);
        assertThat(repository.findMaxVersionForDay("ACC-1", 9L, LocalDate.of(2026, 8, 1)))
                .contains(1);

        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("INSERT INTO portfolio.holding"),
                        eq("ACC-1"),
                        eq(9L),
                        eq(Date.valueOf(LocalDate.of(2026, 8, 1))),
                        eq(3),
                        eq(2),
                        eq(new BigDecimal("1")),
                        eq(new BigDecimal("2")),
                        eq(new BigDecimal("3")),
                        eq(new BigDecimal("4")),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in))))
                .thenReturn(1);

        repository.insert(
                "ACC-1",
                9L,
                LocalDate.of(2026, 8, 1),
                3,
                2,
                new BigDecimal("1"),
                new BigDecimal("2"),
                new BigDecimal("3"),
                new BigDecimal("4"),
                event,
                in);

        verify(jdbc)
                .update(
                        contains("INSERT INTO portfolio.holding"),
                        eq("ACC-1"),
                        eq(9L),
                        eq(Date.valueOf(LocalDate.of(2026, 8, 1))),
                        eq(3),
                        eq(2),
                        eq(new BigDecimal("1")),
                        eq(new BigDecimal("2")),
                        eq(new BigDecimal("3")),
                        eq(new BigDecimal("4")),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)));
    }
}
