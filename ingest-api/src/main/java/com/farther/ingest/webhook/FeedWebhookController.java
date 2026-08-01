package com.farther.ingest.webhook;

import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/webhooks/v1/feeds")
public class FeedWebhookController {

    private final FeedWebhookService feedWebhookService;

    public FeedWebhookController(FeedWebhookService feedWebhookService) {
        this.feedWebhookService = feedWebhookService;
    }

    @PostMapping("/client-portfolio")
    public ResponseEntity<FeedArrivedResponse> clientPortfolioArrived(
            @Valid @RequestBody FeedArrivedRequest request) {
        FeedArrivedResponse response = feedWebhookService.accept(request);
        return ResponseEntity.status(HttpStatus.ACCEPTED).body(response);
    }
}
