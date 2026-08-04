package com.farther.ingest.webhook;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.farther.ingest.config.SecurityConfig;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(controllers = FeedWebhookController.class)
@Import({SecurityConfig.class, FeedWebhookExceptionHandler.class})
class FeedWebhookControllerTest {

    @Autowired private MockMvc mockMvc;

    @MockitoBean private FeedWebhookService feedWebhookService;

    @MockitoBean private JwtDecoder jwtDecoder;

    @Test
    void acceptsWebhookForAdmin() throws Exception {
        when(feedWebhookService.accept(any())).thenReturn(FeedArrivedResponse.accepted("evt-1"));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(
                                        jwt().jwt(
                                                        token ->
                                                                token.claim(
                                                                        "realm_access",
                                                                        Map.of(
                                                                                "roles",
                                                                                List.of("admin"))))
                                                .authorities(
                                                        new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-1")))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.event_id").value("evt-1"))
                .andExpect(jsonPath("$.status").value("accepted"));
    }

    @Test
    void returnsUnprocessableEntityOnChecksumMismatch() throws Exception {
        when(feedWebhookService.accept(any()))
                .thenThrow(new ChecksumMismatchException("evt-2", "provided", "computed"));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-2")))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.event_id").value("evt-2"))
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(
                        jsonPath("$.message")
                                .value(org.hamcrest.Matchers.containsString("Checksum mismatch")));
    }

    @Test
    void returnsContentTooLargeWhenZipExceedsMax() throws Exception {
        when(feedWebhookService.accept(any()))
                .thenThrow(
                        new FeedZipTooLargeException(
                                "evt-9",
                                java.nio.file.Path.of("/farther-feed/landing/big.zip"),
                                2_000_000L,
                                1_048_576L));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-9")))
                .andExpect(status().isContentTooLarge())
                .andExpect(jsonPath("$.event_id").value("evt-9"))
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(
                        jsonPath("$.message")
                                .value(org.hamcrest.Matchers.containsString("Feed zip too large")));
    }

    @Test
    void returnsBadRequestWhenFeedFileMissing() throws Exception {
        when(feedWebhookService.accept(any()))
                .thenThrow(
                        new FeedFileNotFoundException(
                                "evt-4", java.nio.file.Path.of("/tmp/missing.zip")));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-4")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(jsonPath("$.event_id").value("evt-4"))
                .andExpect(
                        jsonPath("$.message")
                                .value(
                                        org.hamcrest.Matchers.containsString(
                                                "Feed file not found")));
    }

    @Test
    void returnsBadRequestWhenAbsolutePathAlreadyRegistered() throws Exception {
        when(feedWebhookService.accept(any()))
                .thenThrow(
                        new DuplicateFeedPathException(
                                "evt-6",
                                java.nio.file.Path.of(
                                        "/tmp/client-portfolio-20260801T174000Z.zip")));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-6")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(jsonPath("$.event_id").value("evt-6"))
                .andExpect(
                        jsonPath("$.message")
                                .value(
                                        org.hamcrest.Matchers.containsString(
                                                "Feed file already registered")))
                .andExpect(
                        jsonPath("$.message")
                                .value(org.hamcrest.Matchers.containsString("absolute_path")));
    }

    @Test
    void returnsBadRequestWhenEventIdReusedWithDifferentPath() throws Exception {
        when(feedWebhookService.accept(any()))
                .thenThrow(
                        new DuplicateEventIdException(
                                "evt-7", "/tmp/client-portfolio-20260801T174000Z.zip"));

        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-7")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(jsonPath("$.event_id").value("evt-7"))
                .andExpect(
                        jsonPath("$.message")
                                .value(
                                        org.hamcrest.Matchers.containsString(
                                                "different absolute_path")));
    }

    @Test
    void returnsBadRequestForUnsupportedChecksumAlgorithm() throws Exception {
        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                {
                                  "event_id": "evt-5",
                                  "event_type": "feed.arrived",
                                  "occurred_at": "2026-08-01T17:40:00Z",
                                  "source": "harness",
                                  "feed": {
                                    "absolute_path": "/tmp/client-portfolio-20260801T174000Z.zip",
                                    "checksum": "abc123",
                                    "checksum_algorithm": "MD5"
                                  }
                                }
                                """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.event_id").value("evt-5"))
                .andExpect(jsonPath("$.status").value("rejected"))
                .andExpect(jsonPath("$.message").value(org.hamcrest.Matchers.containsString("MD5")))
                .andExpect(
                        jsonPath("$.message")
                                .value(
                                        org.hamcrest.Matchers.containsString(
                                                "Accepted values: SHA-256")));
    }

    @Test
    void rejectsWebhookWithoutToken() throws Exception {
        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void rejectsWebhookForNonAdmin() throws Exception {
        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(
                                        jwt().jwt(
                                                        token ->
                                                                token.claim(
                                                                        "realm_access",
                                                                        Map.of(
                                                                                "roles",
                                                                                List.of("viewer"))))
                                                .authorities(
                                                        new SimpleGrantedAuthority("ROLE_VIEWER")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validPayload("evt-3")))
                .andExpect(status().isForbidden());
    }

    @Test
    void rejectsInvalidPayload() throws Exception {
        mockMvc.perform(
                        post("/webhooks/v1/feeds/client-portfolio")
                                .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                {
                                  "event_id": "",
                                  "event_type": "feed.arrived",
                                  "occurred_at": "2026-08-01T17:40:00Z",
                                  "source": "harness",
                                  "feed": {
                                    "absolute_path": "/tmp/x.zip",
                                    "checksum": "abc",
                                    "checksum_algorithm": "SHA-256"
                                  }
                                }
                                """))
                .andExpect(status().isBadRequest());
    }

    private static String validPayload(String eventId) {
        return """
                {
                  "event_id": "%s",
                  "event_type": "feed.arrived",
                  "occurred_at": "2026-08-01T17:40:00Z",
                  "source": "harness",
                  "feed": {
                    "absolute_path": "/tmp/client-portfolio-20260801T174000Z.zip",
                    "checksum": "abc123",
                    "checksum_algorithm": "SHA-256"
                  }
                }
                """
                .formatted(eventId);
    }
}
