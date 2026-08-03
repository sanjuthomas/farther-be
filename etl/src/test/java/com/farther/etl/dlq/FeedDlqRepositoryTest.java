package com.farther.etl.dlq;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.sql.Timestamp;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;

class FeedDlqRepositoryTest {

    private final JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
    private final FeedDlqRepository repository = new FeedDlqRepository(jdbc);

    @Test
    void insertWritesVersionedOpsFeedDlqRow() {
        when(jdbc.update(
                        contains("INSERT INTO ops.feed_dlq"),
                        any(),
                        any(),
                        any(),
                        any(),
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
                "CLT-1",
                "evt-1",
                9L,
                "feed.zip",
                "CLT-1.json",
                "/staging/feed.zip/CLT-1.json",
                "{\"client_id\":\"CLT-1\"}",
                FeedErrorCode.MALFORMED_JSON,
                "Unexpected end-of-input",
                "portfolio",
                2,
                100L,
                3);

        verify(jdbc)
                .update(
                        contains("INSERT INTO ops.feed_dlq"),
                        eq("CLT-1"),
                        eq("evt-1"),
                        eq(9L),
                        eq("feed.zip"),
                        eq("CLT-1.json"),
                        eq("/staging/feed.zip/CLT-1.json"),
                        eq("{\"client_id\":\"CLT-1\"}"),
                        eq("MALFORMED_JSON"),
                        eq("Unexpected end-of-input"),
                        eq("portfolio"),
                        eq(2),
                        eq(100L),
                        eq(3),
                        any(Timestamp.class));
    }
}
