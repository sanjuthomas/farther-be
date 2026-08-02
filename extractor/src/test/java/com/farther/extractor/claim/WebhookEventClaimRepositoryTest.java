package com.farther.extractor.claim;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.nio.file.Path;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.dao.EmptyResultDataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

class WebhookEventClaimRepositoryTest {

    private final JdbcTemplate jdbcTemplate = Mockito.mock(JdbcTemplate.class);
    private final WebhookEventClaimRepository repository = new WebhookEventClaimRepository(jdbcTemplate);

    @Test
    void claimNextAcceptedReturnsMappedRow() {
        ClaimedWebhookEvent claimed =
                new ClaimedWebhookEvent(1L, "evt-1", Path.of("/farther-feed/landing/a.zip"), "extractor-1");
        when(jdbcTemplate.queryForObject(contains("FOR UPDATE SKIP LOCKED"), any(RowMapper.class), eq("extractor-1")))
                .thenReturn(claimed);

        Optional<ClaimedWebhookEvent> result = repository.claimNextAccepted("extractor-1");

        assertThat(result).contains(claimed);
    }

    @Test
    void claimNextAcceptedReturnsEmptyWhenNone() {
        when(jdbcTemplate.queryForObject(contains("FOR UPDATE SKIP LOCKED"), any(RowMapper.class), eq("extractor-1")))
                .thenThrow(new EmptyResultDataAccessException(1));

        assertThat(repository.claimNextAccepted("extractor-1")).isEmpty();
    }

    @Test
    void markProcessedRequiresSingleRowUpdate() {
        when(jdbcTemplate.update(contains("PROCESSED"), eq(3L), eq("extractor-1"))).thenReturn(1);

        repository.markProcessed(3L, "extractor-1");

        verify(jdbcTemplate).update(contains("PROCESSED"), eq(3L), eq("extractor-1"));
    }

    @Test
    void markProcessedFailsWhenNoRowUpdated() {
        when(jdbcTemplate.update(contains("PROCESSED"), eq(3L), eq("extractor-1"))).thenReturn(0);

        assertThatThrownBy(() -> repository.markProcessed(3L, "extractor-1"))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("3");
    }

    @Test
    void releaseToAcceptedUpdatesRow() {
        repository.releaseToAccepted(3L, "extractor-1");

        verify(jdbcTemplate).update(contains("ACCEPTED"), eq(3L), eq("extractor-1"));
    }
}
