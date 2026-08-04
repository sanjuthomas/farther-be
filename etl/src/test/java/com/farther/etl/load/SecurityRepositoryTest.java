package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.LiveSecurity;
import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class SecurityRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final SecurityRepository repository = new SecurityRepository(jdbc);

    @Test
    void findLiveByCusipAndTickerAndNextId() {
        when(jdbc.query(
                        contains("FROM portfolio.security"),
                        ArgumentMatchers.<RowMapper<LiveSecurity>>any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(List.of(new LiveSecurity(9L)));
        assertThat(repository.findLiveByCusipAndTicker("037833100", "AAPL"))
                .contains(new LiveSecurity(9L));

        when(jdbc.queryForObject(eq("SELECT nextval('portfolio.security_id_seq')"), eq(Long.class)))
                .thenReturn(11L);
        assertThat(repository.nextSecurityId()).isEqualTo(11L);

        when(jdbc.queryForObject(eq("SELECT nextval('portfolio.security_id_seq')"), eq(Long.class)))
                .thenReturn(null);
        assertThatThrownBy(repository::nextSecurityId).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void insertWritesRowWithOnConflictDoNothing() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("ON CONFLICT (cusip, ticker)"),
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
        assertThat(repository.insert(9L, 3, "AAPL", "037833100", "Apple", "US_EQUITY", event, in))
                .isTrue();
        verify(jdbc)
                .update(
                        contains("ON CONFLICT (cusip, ticker)"),
                        eq(9L),
                        eq(3),
                        eq("AAPL"),
                        eq("037833100"),
                        eq("Apple"),
                        eq("US_EQUITY"),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }

    @Test
    void insertReturnsFalseWhenConflict() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("ON CONFLICT (cusip, ticker)"),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(0);
        assertThat(repository.insert(9L, 1, "AAPL", "037833100", "Apple", "US_EQUITY", event, in))
                .isFalse();
    }
}
