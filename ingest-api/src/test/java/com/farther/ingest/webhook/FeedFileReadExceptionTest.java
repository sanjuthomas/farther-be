package com.farther.ingest.webhook;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;
import org.junit.jupiter.api.Test;

class FeedFileReadExceptionTest {

    @Test
    void wrapsCauseAndPath() {
        RuntimeException cause = new RuntimeException("disk gone");
        FeedFileReadException withoutEvent =
                new FeedFileReadException(Path.of("/tmp/x.zip"), cause);
        assertThat(withoutEvent.eventId()).isNull();
        assertThat(withoutEvent.status()).isEqualTo("rejected");
        assertThat(withoutEvent.getMessage()).contains("/tmp/x.zip");
        assertThat(withoutEvent.getCause()).isSameAs(cause);

        FeedFileReadException withEvent =
                new FeedFileReadException("evt-9", Path.of("/tmp/y.zip"), cause);
        assertThat(withEvent.eventId()).isEqualTo("evt-9");
    }
}
