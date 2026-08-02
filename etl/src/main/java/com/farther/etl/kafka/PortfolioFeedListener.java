package com.farther.etl.kafka;

import tools.jackson.databind.ObjectMapper;
import com.farther.etl.load.ConcurrentVersionException;
import com.farther.etl.load.PortfolioLoadService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.support.Acknowledgment;
import org.springframework.stereotype.Component;

@Slf4j
@Component
@RequiredArgsConstructor
public class PortfolioFeedListener {

    private final ObjectMapper objectMapper;
    private final PortfolioLoadService portfolioLoadService;

    @KafkaListener(topics = "${etl.topic}", groupId = "${spring.kafka.consumer.group-id}")
    public void onMessage(String payload, Acknowledgment ack) throws Exception {
        FeedFileMessage message = objectMapper.readValue(payload, FeedFileMessage.class);
        try {
            portfolioLoadService.loadFeedFile(message);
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
        }
    }
}
