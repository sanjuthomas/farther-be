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
@Import(SecurityConfig.class)
class FeedWebhookControllerTest {

    @Autowired
    private MockMvc mockMvc;

    @MockitoBean
    private FeedWebhookService feedWebhookService;

    @MockitoBean
    private JwtDecoder jwtDecoder;

    @Test
    void acceptsWebhookForAdmin() throws Exception {
        when(feedWebhookService.accept(any())).thenReturn(new FeedArrivedResponse("evt-1", "accepted"));

        mockMvc.perform(post("/webhooks/v1/feeds/client-portfolio")
                        .with(jwt()
                                .jwt(token -> token.claim("realm_access", Map.of("roles", List.of("admin"))))
                                .authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "event_id": "evt-1",
                                  "event_type": "feed.arrived",
                                  "occurred_at": "2026-08-01T17:40:00Z",
                                  "source": "harness",
                                  "feed": {
                                    "absolute_path": "/tmp/client-portfolio-20260801T174000Z.zip",
                                    "checksum": "abc123",
                                    "checksum_algorithm": "SHA-256"
                                  }
                                }
                                """))
                .andExpect(status().isAccepted())
                .andExpect(jsonPath("$.event_id").value("evt-1"))
                .andExpect(jsonPath("$.status").value("accepted"));
    }

    @Test
    void rejectsWebhookWithoutToken() throws Exception {
        mockMvc.perform(post("/webhooks/v1/feeds/client-portfolio")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void rejectsWebhookForNonAdmin() throws Exception {
        mockMvc.perform(post("/webhooks/v1/feeds/client-portfolio")
                        .with(jwt()
                                .jwt(token -> token.claim("realm_access", Map.of("roles", List.of("viewer"))))
                                .authorities(new SimpleGrantedAuthority("ROLE_VIEWER")))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "event_id": "evt-2",
                                  "event_type": "feed.arrived",
                                  "occurred_at": "2026-08-01T17:40:00Z",
                                  "source": "harness",
                                  "feed": {
                                    "absolute_path": "/tmp/client-portfolio-20260801T174000Z.zip",
                                    "checksum": "abc123",
                                    "checksum_algorithm": "SHA-256"
                                  }
                                }
                                """))
                .andExpect(status().isForbidden());
    }

    @Test
    void rejectsInvalidPayload() throws Exception {
        mockMvc.perform(post("/webhooks/v1/feeds/client-portfolio")
                        .with(jwt().authorities(new SimpleGrantedAuthority("ROLE_ADMIN")))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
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
}
