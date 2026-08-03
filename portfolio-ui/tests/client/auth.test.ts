import { afterEach, describe, expect, it, vi } from "vitest";
import {
  accessTokenExpired,
  beginLogin,
  clearTokens,
  completeLoginIfNeeded,
  ensureFreshTokens,
  loadTokens,
  logout,
  saveTokens,
} from "../../src/client/auth";

afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("auth helpers", () => {
  it("saves and loads tokens", () => {
    saveTokens({ accessToken: "a", expiresAt: 1 });
    expect(loadTokens()).toEqual({ accessToken: "a", expiresAt: 1 });
    clearTokens();
    expect(loadTokens()).toBeNull();
  });

  it("begins login with PKCE challenge", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", {
      href: "http://localhost:8095/",
      origin: "http://localhost:8095",
      assign,
    });
    Object.defineProperty(window, "location", {
      value: {
        href: "",
        origin: "http://localhost:8095",
      },
      writable: true,
    });

    await beginLogin({
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    });
    expect(window.location.href).toContain("/protocol/openid-connect/auth");
    expect(sessionStorage.getItem("portfolio-ui.pkce")).toBeTruthy();
  });

  it("completes login when code is present", async () => {
    sessionStorage.setItem("portfolio-ui.pkce", "verifier");
    vi.stubGlobal("location", {
      href: "http://localhost:8095/?code=abc&session_state=s&iss=x",
      origin: "http://localhost:8095",
    });
    Object.defineProperty(window, "location", {
      configurable: true,
      value: {
        href: "http://localhost:8095/?code=abc&session_state=s&iss=x",
        origin: "http://localhost:8095",
      },
    });
    const replaceState = vi.fn();
    vi.stubGlobal("history", { replaceState });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          access_token: "tok",
          refresh_token: "ref",
          expires_in: 60,
        }),
      ),
    );

    const tokens = await completeLoginIfNeeded({
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    });
    expect(tokens?.accessToken).toBe("tok");
    expect(loadTokens()?.refreshToken).toBe("ref");
  });

  it("logout clears tokens and redirects", async () => {
    saveTokens({ accessToken: "a", expiresAt: 1 });
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { href: "", origin: "http://localhost:8095" },
    });
    await logout({
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    });
    expect(loadTokens()).toBeNull();
    expect(window.location.href).toContain("/protocol/openid-connect/logout");
  });

  it("refreshes expired access tokens via refresh_token grant", async () => {
    const config = {
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    };
    saveTokens({
      accessToken: "old",
      refreshToken: "r1",
      expiresAt: Date.now() - 1,
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({
          access_token: "fresh",
          refresh_token: "r2",
          expires_in: 1800,
        }),
      ),
    );
    const tokens = await ensureFreshTokens(config);
    expect(tokens.accessToken).toBe("fresh");
    expect(loadTokens()?.refreshToken).toBe("r2");
  });

  it("keeps valid tokens without calling Keycloak", async () => {
    const config = {
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    };
    saveTokens({
      accessToken: "live",
      refreshToken: "r",
      expiresAt: Date.now() + 60_000,
    });
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    await expect(ensureFreshTokens(config)).resolves.toMatchObject({ accessToken: "live" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("marks tokens expired within skew window", () => {
    const now = 5_000_000;
    expect(accessTokenExpired({ accessToken: "a", expiresAt: now + 5_000 }, 30_000, now)).toBe(
      true,
    );
  });
});
