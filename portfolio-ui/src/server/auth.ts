import { createRemoteJWKSet, jwtVerify, type JWTPayload } from "jose";
import type { Context, Next } from "hono";
import type { AppConfig } from "./config.js";

export type AuthUser = {
  sub: string;
  preferredUsername?: string;
  roles: string[];
};

declare module "hono" {
  interface ContextVariableMap {
    user: AuthUser;
  }
}

function extractRoles(payload: JWTPayload): string[] {
  const realmAccess = payload.realm_access as { roles?: string[] } | undefined;
  return realmAccess?.roles ?? [];
}

export function createAuthMiddleware(config: AppConfig) {
  const jwks = createRemoteJWKSet(new URL(config.keycloakJwksUri));

  return async (c: Context, next: Next) => {
    if (config.authDisabled) {
      c.set("user", {
        sub: "dev",
        preferredUsername: "dev",
        roles: ["admin"],
      });
      await next();
      return;
    }

    const header = c.req.header("authorization");
    if (!header?.startsWith("Bearer ")) {
      return c.json({ error: "missing_bearer_token" }, 401);
    }
    const token = header.slice("Bearer ".length).trim();
    if (!token) {
      return c.json({ error: "missing_bearer_token" }, 401);
    }

    try {
      const { payload } = await jwtVerify(token, jwks, {
        issuer: config.keycloakIssuer,
      });
      const roles = extractRoles(payload);
      if (!roles.includes("admin")) {
        return c.json({ error: "forbidden", message: "admin role required" }, 403);
      }
      c.set("user", {
        sub: String(payload.sub ?? ""),
        preferredUsername:
          typeof payload.preferred_username === "string"
            ? payload.preferred_username
            : undefined,
        roles,
      });
      await next();
    } catch {
      return c.json({ error: "invalid_token" }, 401);
    }
  };
}
