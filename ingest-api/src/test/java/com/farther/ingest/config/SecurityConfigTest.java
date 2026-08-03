package com.farther.ingest.config;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.security.core.GrantedAuthority;
import org.springframework.security.oauth2.jwt.Jwt;

class SecurityConfigTest {

    private final SecurityConfig securityConfig = new SecurityConfig();

    @Test
    void extractAuthoritiesMapsRealmRolesToSpringRoles() {
        Jwt jwt =
                Jwt.withTokenValue("token")
                        .header("alg", "none")
                        .claim("realm_access", Map.of("roles", List.of("admin", "offline_access")))
                        .issuedAt(Instant.now())
                        .expiresAt(Instant.now().plusSeconds(60))
                        .build();

        var authorities =
                securityConfig.extractAuthorities(jwt).stream()
                        .map(GrantedAuthority::getAuthority)
                        .toList();

        assertThat(authorities).contains("ROLE_ADMIN", "ROLE_OFFLINE_ACCESS");
    }

    @Test
    void extractAuthoritiesSupportsDirectRolesClaimAndRolePrefix() {
        Jwt jwt =
                Jwt.withTokenValue("token")
                        .header("alg", "none")
                        .claim("roles", List.of("ROLE_ADMIN", "viewer"))
                        .issuedAt(Instant.now())
                        .expiresAt(Instant.now().plusSeconds(60))
                        .build();

        var authorities =
                securityConfig.extractAuthorities(jwt).stream()
                        .map(GrantedAuthority::getAuthority)
                        .toList();

        assertThat(authorities).containsExactlyInAnyOrder("ROLE_ADMIN", "ROLE_VIEWER");
    }
}
