package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.LiveClient;
import com.farther.etl.versioning.Versioning;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class ClientRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final ClientRepository repository = new ClientRepository(jdbc);

    @Test
    void findLiveReturnsClientFields() {
        LiveClient current = new LiveClient(1, "Ada", "Lovelace", "a@b.c", "ADV-1");
        when(jdbc.query(
                        contains("FROM portfolio.client"),
                        ArgumentMatchers.<RowMapper<LiveClient>>any(),
                        any(),
                        any()))
                .thenReturn(List.of(current));

        assertThat(repository.findLive("CLT-1")).contains(current);
    }

    @Test
    void closeCurrentRequiresExactlyOneRow() {
        when(jdbc.update(contains("UPDATE portfolio.client"), any(), any(), any(), any()))
                .thenReturn(0);

        assertThatThrownBy(() -> repository.closeCurrent("CLT-1", 1, Instant.now()))
                .isInstanceOf(ConcurrentVersionException.class);
    }

    @Test
    void insertWritesClient() {
        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        Instant in = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(
                        contains("INSERT INTO portfolio.client"),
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

        repository.insert("CLT-1", 1, "Ada", "Lovelace", "a@b.c", "ADV-1", event, in);

        verify(jdbc)
                .update(
                        contains("INSERT INTO portfolio.client"),
                        eq("CLT-1"),
                        eq(1),
                        eq("Ada"),
                        eq("Lovelace"),
                        eq("a@b.c"),
                        eq("ADV-1"),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(in)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }
}
