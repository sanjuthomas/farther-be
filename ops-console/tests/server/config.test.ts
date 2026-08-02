import { afterEach, describe, expect, it } from "vitest";
import { loadConfig } from "../../src/server/config";

const KEYS = [
  "OPS_CONSOLE_PORT",
  "DATABASE_URL",
  "PORTFOLIO_DATABASE_URL",
  "KAFKA_BOOTSTRAP_SERVERS",
  "KAFKA_TOPIC",
  "KAFKA_CONSUMER_GROUPS",
  "CONNECT_URL",
  "CONNECTOR_NAME",
  "KEYCLOAK_ISSUER",
  "KEYCLOAK_JWKS_URI",
  "STATIC_DIR",
  "OPS_CONSOLE_AUTH_DISABLED",
];

afterEach(() => {
  for (const key of KEYS) {
    delete process.env[key];
  }
});

describe("loadConfig", () => {
  it("uses defaults when env is unset", () => {
    const cfg = loadConfig();
    expect(cfg.port).toBe(8085);
    expect(cfg.kafkaTopic).toBe("portfolio");
    expect(cfg.kafkaConsumerGroups).toEqual(["farther-etl"]);
    expect(cfg.authDisabled).toBe(false);
    expect(cfg.staticDir).toBeNull();
    expect(cfg.portfolioDatabaseUrl).toContain("/farther");
  });

  it("reads overrides from env", () => {
    process.env.OPS_CONSOLE_PORT = "8099";
    process.env.DATABASE_URL = "postgresql://x/y";
    process.env.PORTFOLIO_DATABASE_URL = "postgresql://x/farther";
    process.env.STATIC_DIR = "/app/dist/client";
    process.env.OPS_CONSOLE_AUTH_DISABLED = "true";
    process.env.KAFKA_CONSUMER_GROUPS = "farther-etl, other-group ";
    const cfg = loadConfig();
    expect(cfg.port).toBe(8099);
    expect(cfg.databaseUrl).toBe("postgresql://x/y");
    expect(cfg.portfolioDatabaseUrl).toBe("postgresql://x/farther");
    expect(cfg.staticDir).toBe("/app/dist/client");
    expect(cfg.authDisabled).toBe(true);
    expect(cfg.kafkaConsumerGroups).toEqual(["farther-etl", "other-group"]);
  });

  it("rejects non-integer port", () => {
    process.env.OPS_CONSOLE_PORT = "nope";
    expect(() => loadConfig()).toThrow(/integer/);
  });
});
