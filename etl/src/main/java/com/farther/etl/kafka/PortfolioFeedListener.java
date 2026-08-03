package com.farther.etl.kafka;

import com.farther.etl.dlq.FeedDlqService;
import com.farther.etl.dlq.FeedErrorCode;
import com.farther.etl.dlq.FeedFailureClassifier;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.retry.Retry;
import lombok.extern.slf4j.Slf4j;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.support.Acknowledgment;
import org.springframework.stereotype.Component;
import tools.jackson.databind.ObjectMapper;

@Slf4j
@Component
public class PortfolioFeedListener {

    private final ObjectMapper objectMapper;
    private final PortfolioLoadService portfolioLoadService;
    private final FeedDlqService feedDlqService;
    private final Retry dbRetry;

    public PortfolioFeedListener(
            ObjectMapper objectMapper,
            PortfolioLoadService portfolioLoadService,
            FeedDlqService feedDlqService,
            @Qualifier("dbRetry") Retry dbRetry) {
        this.objectMapper = objectMapper;
        this.portfolioLoadService = portfolioLoadService;
        this.feedDlqService = feedDlqService;
        this.dbRetry = dbRetry;
    }

    @KafkaListener(topics = "${etl.topic}", groupId = "${spring.kafka.consumer.group-id}")
    public void onMessage(String payload, ConsumerRecord<String, String> record, Acknowledgment ack)
            throws Exception {
        FeedFileMessage message;
        try {
            message = objectMapper.readValue(payload, FeedFileMessage.class);
        } catch (Exception ex) {
            FeedFileMessage empty = new FeedFileMessage();
            empty.setAbsolutePath(null);
            feedDlqService.record(
                    empty,
                    payload,
                    FeedErrorCode.COORDINATES_INVALID,
                    ex.getMessage(),
                    record.topic(),
                    record.partition(),
                    record.offset(),
                    1);
            ack.acknowledge();
            return;
        }

        try {
            dbRetry.executeCheckedSupplier(
                    () -> {
                        portfolioLoadService.loadFeedFile(message);
                        return null;
                    });
            ack.acknowledge();
        } catch (ConcurrentVersionException ex) {
            log.warn("Concurrent version conflict, will retry: {}", ex.getMessage());
            throw ex;
        } catch (Exception ex) {
            Throwable root = FeedFailureClassifier.root(ex);
            if (FeedFailureClassifier.isPoison(root) || FeedFailureClassifier.isPoison(ex)) {
                // Durable DLQ first; ack only after insert succeeds.
                feedDlqService.recordPoison(
                        message, root instanceof Exception ? root : ex, record, 1);
                ack.acknowledge();
                return;
            }
            if (FeedFailureClassifier.isTransient(root) || FeedFailureClassifier.isTransient(ex)) {
                log.error(
                        "Transient failure loading feed file clientId={} path={}: {}",
                        message.getClientId(),
                        message.getAbsolutePath(),
                        ex.getMessage());
                throw ex;
            }
            log.error(
                    "Unknown failure loading feed file clientId={} path={}: {}",
                    message.getClientId(),
                    message.getAbsolutePath(),
                    ex.getMessage());
            // Kafka error handler retries (configurable) then DLQs via recoverer.
            throw ex;
        } catch (Throwable t) {
            if (t instanceof Error error) {
                throw error;
            }
            throw new Exception(t);
        }
    }
}
