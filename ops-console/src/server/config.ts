function env(name: string, fallback?: string): string {
  const value = process.env[name] ?? fallback;
  if (value === undefined || value === "") {
    throw new Error(`Missing required env var: ${name}`);
  }
  return value;
}

function envInt(name: string, fallback: number): number {
  const raw = process.env[name];
  if (raw === undefined || raw === "") {
    return fallback;
  }
  const n = Number.parseInt(raw, 10);
  if (Number.isNaN(n)) {
    throw new Error(`Env var ${name} must be an integer`);
  }
  return n;
}

export type AppConfig = {
  port: number;
  databaseUrl: string;
  portfolioDatabaseUrl: string;
  kafkaBootstrapServers: string;
  kafkaTopic: string;
  /** Consumer groups to include in lag (comma-separated env). */
  kafkaConsumerGroups: string[];
  connectUrl: string;
  connectorName: string;
  keycloakIssuer: string;
  keycloakJwksUri: string;
  staticDir: string | null;
  authDisabled: boolean;
  feedLandingDir: string;
  ingestApiBaseUrl: string;
  resubmitMonitorIntervalMs: number;
};

function envCsv(name: string, fallback: string): string[] {
  return (process.env[name] ?? fallback)
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
}

export function loadConfig(): AppConfig {
  return {
    port: envInt("OPS_CONSOLE_PORT", 8085),
    databaseUrl: env("DATABASE_URL", "postgresql://farther:farther@localhost:5433/farther_ops"),
    portfolioDatabaseUrl: env(
      "PORTFOLIO_DATABASE_URL",
      "postgresql://farther:farther@localhost:5433/farther",
    ),
    kafkaBootstrapServers: env("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
    kafkaTopic: env("KAFKA_TOPIC", "portfolio"),
    kafkaConsumerGroups: envCsv("KAFKA_CONSUMER_GROUPS", "farther-etl"),
    connectUrl: env("CONNECT_URL", "http://localhost:8084"),
    connectorName: env("CONNECTOR_NAME", "feed-file-connector"),
    keycloakIssuer: env("KEYCLOAK_ISSUER", "http://localhost:8083/realms/farther"),
    keycloakJwksUri: env(
      "KEYCLOAK_JWKS_URI",
      "http://localhost:8083/realms/farther/protocol/openid-connect/certs",
    ),
    staticDir: process.env.STATIC_DIR ?? null,
    authDisabled: process.env.OPS_CONSOLE_AUTH_DISABLED === "true",
    feedLandingDir: env("FEED_LANDING_DIR", "/farther-feed/landing"),
    ingestApiBaseUrl: env("INGEST_API_BASE_URL", "http://localhost:8080"),
    resubmitMonitorIntervalMs: envInt("RESUBMIT_MONITOR_INTERVAL_MS", 5000),
  };
}
