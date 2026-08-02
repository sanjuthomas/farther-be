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
  portfolioDatabaseUrl: string;
  keycloakIssuer: string;
  keycloakJwksUri: string;
  keycloakClientId: string;
  staticDir: string | null;
  authDisabled: boolean;
};

export function loadConfig(): AppConfig {
  return {
    port: envInt("PORTFOLIO_UI_PORT", 8095),
    portfolioDatabaseUrl: env(
      "PORTFOLIO_DATABASE_URL",
      "postgresql://farther:farther@localhost:5433/farther",
    ),
    keycloakIssuer: env(
      "KEYCLOAK_ISSUER",
      "http://localhost:8083/realms/farther",
    ),
    keycloakJwksUri: env(
      "KEYCLOAK_JWKS_URI",
      "http://localhost:8083/realms/farther/protocol/openid-connect/certs",
    ),
    keycloakClientId: env("KEYCLOAK_CLIENT_ID", "portfolio-ui"),
    staticDir: process.env.STATIC_DIR ?? null,
    authDisabled: process.env.PORTFOLIO_UI_AUTH_DISABLED === "true",
  };
}
