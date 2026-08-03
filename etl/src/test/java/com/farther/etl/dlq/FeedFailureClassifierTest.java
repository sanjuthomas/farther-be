package com.farther.etl.dlq;

import static org.assertj.core.api.Assertions.assertThat;

import com.farther.etl.load.ConcurrentVersionException;
import java.lang.reflect.UndeclaredThrowableException;
import java.nio.file.NoSuchFileException;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;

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
        assertThat(FeedFailureClassifier.isPoison(new DataIntegrityViolationException("uq")))
                .isTrue();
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
        assertThat(FeedFailureClassifier.isTransient(new DataIntegrityViolationException("uq")))
                .isFalse();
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
                                new IllegalArgumentException("accounts must be non-empty")))
                .isEqualTo(FeedErrorCode.MISSING_FIELD);
        assertThat(FeedFailureClassifier.errorCode(new IllegalArgumentException("other")))
                .isEqualTo(FeedErrorCode.MISSING_FIELD);
        assertThat(FeedFailureClassifier.errorCode(new IllegalStateException("boom")))
                .isEqualTo(FeedErrorCode.UNKNOWN);
    }
}
