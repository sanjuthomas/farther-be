package com.farther.etl.load;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.etl.versioning.LiveHolding;
import com.farther.etl.versioning.LiveVersion;
import com.farther.etl.versioning.Versioning;
import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentMatchers;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class HoldingRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final HoldingRepository repository = new HoldingRepository(jdbc);

    @Test
    void findCloseAndInsert() {
        when(jdbc.query(
                        contains("SELECT version_number"),
                        ArgumentMatchers.<RowMapper<LiveVersion>>any(),
                        any(),
                        any(),
                        any()))
                .thenReturn(List.of(new LiveVersion(1)));
        assertThat(repository.findLive("ACC-1", 9L)).contains(new LiveVersion(1));

        Instant out = Instant.parse("2026-08-02T12:00:00Z");
        when(jdbc.update(contains("UPDATE portfolio.holding"), any(), any(), any(), any(), any()))
                .thenReturn(1);
        repository.closeCurrent("ACC-1", 9L, 1, out);

        when(jdbc.update(contains("UPDATE portfolio.holding"), any(), any(), any(), any(), any()))
                .thenReturn(0);
        assertThatThrownBy(() -> repository.closeCurrent("ACC-1", 9L, 1, out))
                .isInstanceOf(ConcurrentVersionException.class);

        Instant event = Instant.parse("2025-03-02T14:30:00Z");
        when(jdbc.update(
                        contains("INSERT INTO portfolio.holding"),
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
                9L,
                2,
                new BigDecimal("1"),
                new BigDecimal("2"),
                new BigDecimal("3"),
                new BigDecimal("4"),
                event,
                out);
        verify(jdbc)
                .update(
                        contains("INSERT INTO portfolio.holding"),
                        eq("ACC-1"),
                        eq(9L),
                        eq(2),
                        eq(new BigDecimal("1")),
                        eq(new BigDecimal("2")),
                        eq(new BigDecimal("3")),
                        eq(new BigDecimal("4")),
                        eq(Timestamp.from(event)),
                        eq(Timestamp.from(out)),
                        eq(Timestamp.from(Versioning.CURRENT_OUT)));
    }

    @Test
    void findLiveByAccount() {
        when(jdbc.query(
                        contains("SELECT security_id, version_number"),
                        ArgumentMatchers.<RowMapper<LiveHolding>>any(),
                        eq("ACC-1"),
                        any()))
                .thenReturn(List.of(new LiveHolding(9L, 2), new LiveHolding(11L, 1)));

        assertThat(repository.findLiveByAccount("ACC-1"))
                .containsExactly(new LiveHolding(9L, 2), new LiveHolding(11L, 1));
    }

    @Test
    void findMaxVersion() {
        when(jdbc.query(
                        contains("SELECT MAX(version_number)"),
                        ArgumentMatchers
                                .<org.springframework.jdbc.core.ResultSetExtractor<Integer>>any(),
                        eq("ACC-1"),
                        eq(9L)))
                .thenReturn(3);

        assertThat(repository.findMaxVersion("ACC-1", 9L)).contains(3);

        when(jdbc.query(
                        contains("SELECT MAX(version_number)"),
                        ArgumentMatchers
                                .<org.springframework.jdbc.core.ResultSetExtractor<Integer>>any(),
                        eq("ACC-1"),
                        eq(9L)))
                .thenReturn(null);
        assertThat(repository.findMaxVersion("ACC-1", 9L)).isEmpty();
    }
}
