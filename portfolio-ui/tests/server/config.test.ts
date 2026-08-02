import { afterEach, describe, expect, it } from "vitest";
import { loadConfig } from "../../src/server/config";

const original = { ...process.env };

afterEach(() => {
  process.env = { ...original };
});

describe("loadConfig", () => {
  it("uses defaults for local development", () => {
    delete process.env.PORTFOLIO_UI_PORT;
    delete process.env.PORTFOLIO_DATABASE_URL;
    delete process.env.KEYCLOAK_ISSUER;
    delete process.env.KEYCLOAK_JWKS_URI;
    delete process.env.KEYCLOAK_CLIENT_ID;
    delete process.env.PORTFOLIO_UI_AUTH_DISABLED;
    delete process.env.STATIC_DIR;

    const config = loadConfig();
    expect(config.port).toBe(8095);
    expect(config.keycloakClientId).toBe("portfolio-ui");
    expect(config.authDisabled).toBe(false);
  });

  it("reads auth disabled flag", () => {
    process.env.PORTFOLIO_UI_AUTH_DISABLED = "true";
    expect(loadConfig().authDisabled).toBe(true);
  });
});
