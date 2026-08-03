package com.farther.etl.dlq;

import static org.assertj.core.api.Assertions.assertThat;

import com.farther.etl.load.ConcurrentVersionException;
import java.nio.file.NoSuchFileException;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.DataIntegrityViolationException;

class FeedFailureClassifierTest {

    @Test
    void classifiesPoisonAndTransient() {
        assertThat(FeedFailureClassifier.isPoison(
                        new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "x")))
                .isTrue();
        assertThat(FeedFailureClassifier.isPoison(new IllegalArgumentException("client_id is required")))
                .isTrue();
        assertThat(FeedFailureClassifier.isPoison(new NoSuchFileException("/x")))
                .isTrue();
        assertThat(FeedFailureClassifier.isPoison(new DataIntegrityViolationException("uq")))
                .isTrue();
        assertThat(FeedFailureClassifier.isTransient(new ConcurrentVersionException("c")))
                .isTrue();
        assertThat(FeedFailureClassifier.isTransient(new DataAccessResourceFailureException("db")))
                .isTrue();
        assertThat(FeedFailureClassifier.isTransient(
                        new PoisonFeedException(FeedErrorCode.TOTAL_VALUE, "x")))
                .isFalse();
    }

    @Test
    void mapsErrorCodes() {
        assertThat(FeedFailureClassifier.errorCode(
                        new PoisonFeedException(FeedErrorCode.CLOSED_WITH_HOLDINGS, "x")))
                .isEqualTo(FeedErrorCode.CLOSED_WITH_HOLDINGS);
        assertThat(FeedFailureClassifier.errorCode(new IllegalArgumentException("total_value mismatch")))
                .isEqualTo(FeedErrorCode.TOTAL_VALUE);
        assertThat(FeedFailureClassifier.errorCode(new NoSuchFileException("/x")))
                .isEqualTo(FeedErrorCode.STAGING_FILE_MISSING);
        assertThat(FeedFailureClassifier.errorCode(new IllegalStateException("boom")))
                .isEqualTo(FeedErrorCode.UNKNOWN);
    }
}
