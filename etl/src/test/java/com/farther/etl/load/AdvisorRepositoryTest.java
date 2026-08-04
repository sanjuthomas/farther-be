package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class AdvisorRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final AdvisorRepository repository = new AdvisorRepository(jdbc);

    @Test
    void existsLiveReturnsTrueWhenRowPresent() {
        when(jdbc.query(
                        contains("FROM portfolio.advisor"),
                        ArgumentMatchers.<RowMapper<Boolean>>any(),
                        any(),
                        any()))
                .thenReturn(List.of(Boolean.TRUE));

        assertThat(repository.existsLive("ADV-1")).isTrue();
    }

    @Test
    void existsLiveReturnsFalseWhenEmpty() {
        when(jdbc.query(
                        contains("FROM portfolio.advisor"),
                        ArgumentMatchers.<RowMapper<Boolean>>any(),
                        any(),
                        any()))
                .thenReturn(List.of());

        assertThat(repository.existsLive("ADV-1")).isFalse();
    }

    @Test
    void insertWritesRowWithOnConflictDoNothing() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("ON CONFLICT ON CONSTRAINT advisor_business_out_uq DO NOTHING"),
                        any(),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(1);

        assertThat(repository.insert("ADV-1", 1, event, in)).isTrue();

        verify(jdbc)
                .update(
                        contains("ON CONFLICT ON CONSTRAINT advisor_business_out_uq DO NOTHING"),
                        eq("ADV-1"),
                        eq(1),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }

    @Test
    void insertReturnsFalseWhenConflict() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("ON CONFLICT ON CONSTRAINT advisor_business_out_uq DO NOTHING"),
                        any(),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(0);

        assertThat(repository.insert("ADV-1", 1, event, in)).isFalse();
    }
}
