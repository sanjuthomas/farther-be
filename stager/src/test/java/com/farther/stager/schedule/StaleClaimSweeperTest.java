package com.farther.stager.schedule;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.farther.stager.claim.WebhookEventClaimRepository;
import com.farther.stager.config.StagerProperties;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.EmptyResultDataAccessException;

class StaleClaimSweeperTest {

    private final WebhookEventClaimRepository claimRepository =
            Mockito.mock(WebhookEventClaimRepository.class);
    private final StagerProperties properties =
            new StagerProperties(
                    "stager-1",
                    Path.of("/farther-feed/landing"),
                    Path.of("/farther-feed/staging"),
                    "portfolio",
                    2500L,
                    1000L,
                    100,
                    3,
                    300_000L,
                    300_000L,
                    new StagerProperties.DbRetry(3, 1L, 2.0, 0.0));
    private final Retry retry =
            Retry.of(
                    "dbRetry",
                    RetryConfig.custom()
                            .maxAttempts(3)
                            .intervalFunction(
                                    IntervalFunction.ofExponentialBackoff(
                                            Duration.ofMillis(1), 1.0))
                            .retryExceptions(DataAccessResourceFailureException.class)
                            .ignoreExceptions(
                                    DataIntegrityViolationException.class,
                                    EmptyResultDataAccessException.class)
                            .build());
    private StaleClaimSweeper sweeper;

    @BeforeEach
    void setUp() {
        sweeper = new StaleClaimSweeper(claimRepository, properties, retry);
    }

    @Test
    void reclaimStaleClaimsInvokesRepositoryWithLeaseSeconds() {
        when(claimRepository.tryReclaimStaleProcessingClaims(300L))
                .thenReturn(Optional.of(List.of(11L, 12L)));

        assertThat(sweeper.reclaimStaleClaims()).containsExactly(11L, 12L);

        verify(claimRepository).tryReclaimStaleProcessingClaims(eq(300L));
    }

    @Test
    void reclaimStaleClaimsNoOpsWhenNothingStale() {
        when(claimRepository.tryReclaimStaleProcessingClaims(300L))
                .thenReturn(Optional.of(List.of()));

        assertThat(sweeper.reclaimStaleClaims()).isEmpty();

        verify(claimRepository).tryReclaimStaleProcessingClaims(300L);
        verify(claimRepository, never()).releaseToAccepted(Mockito.anyLong(), Mockito.anyString());
    }

    @Test
    void reclaimStaleClaimsSkipsWhenAdvisoryLockNotHeld() {
        when(claimRepository.tryReclaimStaleProcessingClaims(300L)).thenReturn(Optional.empty());

        assertThat(sweeper.reclaimStaleClaims()).isEmpty();

        verify(claimRepository).tryReclaimStaleProcessingClaims(300L);
        verify(claimRepository, never()).reclaimStaleProcessingClaims(Mockito.anyLong());
    }
}
