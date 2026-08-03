package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.LiveVersion;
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
    void findLiveReturnsVersion() {
        when(jdbc.query(
                        contains("FROM portfolio.advisor"),
                        ArgumentMatchers.<RowMapper<LiveVersion>>any(),
                        any(),
                        any()))
                .thenReturn(List.of(new LiveVersion(2)));

        assertThat(repository.findLive("ADV-1")).contains(new LiveVersion(2));
    }

    @Test
    void closeCurrentUpdatesOrThrows() {
        Instant out = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("UPDATE portfolio.advisor"),
                        eq(Timestamp.from(out)),
                        eq("ADV-1"),
                        eq(2),
                        eq(Timestamp.from(Versioning.CURRENT_OUT))))
                .thenReturn(1);

        repository.closeCurrent("ADV-1", 2, out);

        when(jdbc.update(contains("UPDATE portfolio.advisor"), any(), any(), any(), any()))
                .thenReturn(0);
        assertThatThrownBy(() -> repository.closeCurrent("ADV-1", 2, out))
                .isInstanceOf(ConcurrentVersionException.class);
    }

    @Test
    void insertWritesRow() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("INSERT INTO portfolio.advisor"),
                        any(),
                        any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(1);

        repository.insert("ADV-1", 1, event, in);

        verify(jdbc)
                .update(
                        contains("INSERT INTO portfolio.advisor"),
                        eq("ADV-1"),
                        eq(1),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }
}
