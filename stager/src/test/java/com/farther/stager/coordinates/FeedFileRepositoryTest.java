package com.farther.stager.coordinates;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.unzip.StagedFile;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;

class FeedFileRepositoryTest {

    private final JdbcTemplate jdbcTemplate = Mockito.mock(JdbcTemplate.class);
    private final FeedFileRepository repository = new FeedFileRepository(jdbcTemplate);

    @Test
    void saveAllInsertsEachFileAndCountsInsertedRows() {
        StagedFile first =
                new StagedFile(
                        "feed.zip",
                        "CLT-1.json",
                        "CLT-1",
                        Path.of("/farther-feed/staging/feed.zip/CLT-1.json"));
        StagedFile second =
                new StagedFile(
                        "feed.zip",
                        "CLT-2.json",
                        "CLT-2",
                        Path.of("/farther-feed/staging/feed.zip/CLT-2.json"));
        when(jdbcTemplate.update(
                        contains("INSERT INTO ops.feed_file"),
                        eq(9L),
                        eq("evt-1"),
                        eq("feed.zip"),
                        eq("CLT-1.json"),
                        eq("CLT-1"),
                        eq("/farther-feed/staging/feed.zip/CLT-1.json")))
                .thenReturn(1);
        when(jdbcTemplate.update(
                        contains("INSERT INTO ops.feed_file"),
                        eq(9L),
                        eq("evt-1"),
                        eq("feed.zip"),
                        eq("CLT-2.json"),
                        eq("CLT-2"),
                        eq("/farther-feed/staging/feed.zip/CLT-2.json")))
                .thenReturn(0);

        int inserted = repository.saveAll(9L, "evt-1", List.of(first, second));

        assertThat(inserted).isEqualTo(1);
        verify(jdbcTemplate)
                .update(
                        contains("ON CONFLICT (zip_file_name, file_name) DO NOTHING"),
                        eq(9L),
                        eq("evt-1"),
                        eq("feed.zip"),
                        eq("CLT-1.json"),
                        eq("CLT-1"),
                        eq("/farther-feed/staging/feed.zip/CLT-1.json"));
    }
}
