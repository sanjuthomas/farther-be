package com.farther.etl.kafka;

import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import io.github.resilience4j.retry.Retry;
import lombok.extern.slf4j.Slf4j;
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
    private final Retry dbRetry;

    public PortfolioFeedListener(
            ObjectMapper objectMapper,
            PortfolioLoadService portfolioLoadService,
            @Qualifier("dbRetry") Retry dbRetry) {
        this.objectMapper = objectMapper;
        this.portfolioLoadService = portfolioLoadService;
        this.dbRetry = dbRetry;
    }

    @KafkaListener(topics = "${etl.topic}", groupId = "${spring.kafka.consumer.group-id}")
    public void onMessage(String payload, Acknowledgment ack) throws Exception {
        FeedFileMessage message = objectMapper.readValue(payload, FeedFileMessage.class);
        try {
            dbRetry.executeCheckedSupplier(() -> {
                portfolioLoadService.loadFeedFile(message);
                return null;
            });
            ack.acknowledge();
        } catch (ConcurrentVersionException ex) {
            log.warn("Concurrent version conflict, will retry: {}", ex.getMessage());
            throw ex;
        } catch (Exception ex) {
            log.error(
                    "Failed to load feed file clientId={} path={}: {}",
                    message.getClientId(),
                    message.getAbsolutePath(),
                    ex.getMessage());
            throw ex;
        } catch (Throwable t) {
            if (t instanceof Error error) {
                throw error;
            }
            throw new Exception(t);
        }
    }
}
