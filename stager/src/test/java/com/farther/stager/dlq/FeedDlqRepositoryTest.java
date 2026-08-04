package com.farther.stager.dlq;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;

import java.sql.Timestamp;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;

class FeedDlqRepositoryTest {

    @Test
    void insertStagingFailedWritesNewDlqRow() {
        JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
        FeedDlqRepository repository = new FeedDlqRepository(jdbc);

        repository.insertStagingFailed(
                "evt-1", 9L, "feed.zip", "/farther-feed/landing/feed.zip", "corrupt", 3);

        verify(jdbc)
                .update(
                        org.mockito.ArgumentMatchers.contains("INSERT INTO ops.feed_dlq"),
                        eq("evt-1"),
                        eq(9L),
                        eq("feed.zip"),
                        eq("/farther-feed/landing/feed.zip"),
                        eq(FeedDlqRepository.STAGING_FAILED),
                        eq("corrupt"),
                        eq(3),
                        any(Timestamp.class));
    }

    @Test
    void insertStagingFailedUsesCodeWhenDetailBlank() {
        JdbcTemplate jdbc = Mockito.mock(JdbcTemplate.class);
        FeedDlqRepository repository = new FeedDlqRepository(jdbc);

        repository.insertStagingFailed("evt-1", 9L, "feed.zip", "/path/feed.zip", "  ", 0);

        verify(jdbc)
                .update(
                        org.mockito.ArgumentMatchers.contains("INSERT INTO ops.feed_dlq"),
                        eq("evt-1"),
                        eq(9L),
                        eq("feed.zip"),
                        eq("/path/feed.zip"),
                        eq(FeedDlqRepository.STAGING_FAILED),
                        eq(FeedDlqRepository.STAGING_FAILED),
                        eq(1),
                        any(Timestamp.class));
    }
}
