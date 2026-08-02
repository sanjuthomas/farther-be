import type { AppConfig } from "../src/server/config";

export function testConfig(overrides: Partial<AppConfig> = {}): AppConfig {
  return {
    port: 8095,
    portfolioDatabaseUrl: "postgresql://farther:farther@localhost:5433/farther",
    keycloakIssuer: "http://localhost:8083/realms/farther",
    keycloakJwksUri:
      "http://localhost:8083/realms/farther/protocol/openid-connect/certs",
    keycloakClientId: "portfolio-ui",
    staticDir: null,
    authDisabled: true,
    ...overrides,
  };
}
