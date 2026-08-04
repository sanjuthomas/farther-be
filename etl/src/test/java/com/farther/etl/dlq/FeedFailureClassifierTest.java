package com.farther.etl.dlq;

import static org.assertj.core.api.Assertions.assertThat;

import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.DuplicatePayloadException;
import java.lang.reflect.UndeclaredThrowableException;
import java.nio.file.NoSuchFileException;
import java.sql.SQLException;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.dao.DuplicateKeyException;

class FeedFailureClassifierTest {

    @Test
    void classifiesPoisonAndTransient() {
        assertThat(
                        FeedFailureClassifier.isPoison(
                                new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "x")))
                .isTrue();
        assertThat(
                        FeedFailureClassifier.isPoison(
                                new IllegalArgumentException("client_id is required")))
                .isTrue();
        assertThat(FeedFailureClassifier.isPoison(new NoSuchFileException("/x"))).isTrue();
        assertThat(
                        FeedFailureClassifier.isPoison(
                                new RuntimeException("unknown account status FROZEN")))
                .isTrue();
        assertThat(FeedFailureClassifier.isTransient(new ConcurrentVersionException("c"))).isTrue();
        assertThat(FeedFailureClassifier.isTransient(new DataAccessResourceFailureException("db")))
                .isTrue();
        assertThat(
                        FeedFailureClassifier.isTransient(
                                new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "x")))
                .isFalse();
    }

    @Test
    void uniqueViolationsAreTransientNotPoison() {
        DuplicateKeyException dup = new DuplicateKeyException("duplicate key");
        assertThat(FeedFailureClassifier.isPoison(dup)).isFalse();
        assertThat(FeedFailureClassifier.isTransient(dup)).isTrue();

        DataIntegrityViolationException wrapped =
                new DataIntegrityViolationException(
                        "uq", new SQLException("duplicate key", PG_UNIQUE_VIOLATION));
        assertThat(FeedFailureClassifier.isPoison(wrapped)).isFalse();
        assertThat(FeedFailureClassifier.isTransient(wrapped)).isTrue();
        assertThat(FeedFailureClassifier.isUniqueViolation(wrapped)).isTrue();
    }

    @Test
    void duplicatePayloadIsIdempotentSuccessNotPoisonOrTransient() {
        DuplicatePayloadException dup = new DuplicatePayloadException("abc", "f.json", null);
        assertThat(FeedFailureClassifier.isPoison(dup)).isFalse();
        assertThat(FeedFailureClassifier.isTransient(dup)).isFalse();
        assertThat(FeedFailureClassifier.isDuplicatePayload(dup)).isTrue();
    }

    @Test
    void nonUniqueIntegrityIsNeitherPoisonNorTransient() {
        DataIntegrityViolationException other =
                new DataIntegrityViolationException(
                        "check", new SQLException("check_violation", "23514"));
        assertThat(FeedFailureClassifier.isPoison(other)).isFalse();
        assertThat(FeedFailureClassifier.isTransient(other)).isFalse();
    }

    @Test
    void unwrapsCompletionAndMeaningfulCauses() {
        Throwable wrapped =
                new CompletionException(
                        new PoisonFeedException(
                                FeedErrorCode.CLOSED_WITH_HOLDINGS, "closed+holdings"));
        assertThat(FeedFailureClassifier.root(wrapped)).isInstanceOf(PoisonFeedException.class);
        assertThat(FeedFailureClassifier.isPoison(wrapped)).isTrue();
        assertThat(FeedFailureClassifier.errorCode(wrapped))
                .isEqualTo(FeedErrorCode.CLOSED_WITH_HOLDINGS);
    }

    @Test
    void rootUnwrapsExecutionAndUndeclaredThrowableWrappers() {
        IllegalArgumentException cause = new IllegalArgumentException("client_id is required");
        assertThat(FeedFailureClassifier.root(new ExecutionException(cause))).isSameAs(cause);
        assertThat(FeedFailureClassifier.root(new UndeclaredThrowableException(cause)))
                .isSameAs(cause);
    }

    @Test
    void rootWalksMeaningfulCauseChain() {
        IllegalArgumentException inner = new IllegalArgumentException("total_value mismatch");
        Throwable wrapped = new RuntimeException(inner);
        assertThat(FeedFailureClassifier.root(wrapped))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(FeedFailureClassifier.errorCode(wrapped)).isEqualTo(FeedErrorCode.TOTAL_VALUE);
    }

    @Test
    void mapsErrorCodes() {
        assertThat(
                        FeedFailureClassifier.errorCode(
                                new PoisonFeedException(FeedErrorCode.CLOSED_WITH_HOLDINGS, "x")))
                .isEqualTo(FeedErrorCode.CLOSED_WITH_HOLDINGS);
        assertThat(
                        FeedFailureClassifier.errorCode(
                                new IllegalArgumentException("total_value mismatch")))
                .isEqualTo(FeedErrorCode.TOTAL_VALUE);
        assertThat(FeedFailureClassifier.errorCode(new NoSuchFileException("/x")))
                .isEqualTo(FeedErrorCode.STAGING_FILE_MISSING);
        assertThat(FeedFailureClassifier.errorCode(new DataIntegrityViolationException("uq")))
                .isEqualTo(FeedErrorCode.DATA_INTEGRITY);
        assertThat(
                        FeedFailureClassifier.errorCode(
                                new IllegalArgumentException("Unknown account status: FROZEN")))
                .isEqualTo(FeedErrorCode.UNKNOWN_STATUS);
        assertThat(
                        FeedFailureClassifier.errorCode(
                                new IllegalArgumentException(
                                        "last_updated must not be in the future (got 2099-01-01T00:00:00Z, now=2026-08-04T12:00:00Z)")))
                .isEqualTo(FeedErrorCode.FUTURE_LAST_UPDATED);
        assertThat(
                        FeedFailureClassifier.isPoison(
                                new IllegalArgumentException(
                                        "last_updated must not be in the future")))
                .isTrue();
        assertThat(
                        FeedFailureClassifier.errorCode(
                                new IllegalArgumentException("accounts must be non-empty")))
                .isEqualTo(FeedErrorCode.MISSING_FIELD);
        assertThat(FeedFailureClassifier.errorCode(new IllegalArgumentException("other")))
                .isEqualTo(FeedErrorCode.MISSING_FIELD);
        assertThat(FeedFailureClassifier.errorCode(new IllegalStateException("boom")))
                .isEqualTo(FeedErrorCode.UNKNOWN);
    }

    private static final String PG_UNIQUE_VIOLATION = "23505";
}
