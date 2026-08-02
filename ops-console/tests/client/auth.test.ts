import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  beginLogin,
  clearTokens,
  completeLoginIfNeeded,
  loadTokens,
  logout,
  saveTokens,
} from "../../src/client/auth";

const config = {
  keycloakIssuer: "http://localhost:8083/realms/farther",
  keycloakClientId: "ops-console",
  authDisabled: false,
};

function stubLocation(href: string) {
  const url = new URL(href);
  const locationMock = {
    get href() {
      return url.toString();
    },
    set href(next: string) {
      const parsed = new URL(next, url.origin);
      url.href = parsed.href;
    },
    get origin() {
      return url.origin;
    },
    get pathname() {
      return url.pathname;
    },
    get search() {
      return url.search;
    },
    assign: vi.fn(),
    replace: vi.fn(),
  };
  Object.defineProperty(window, "location", {
    configurable: true,
    value: locationMock,
  });
  return url;
}

beforeEach(() => {
  sessionStorage.clear();
  stubLocation("http://localhost:8085/");
  vi.stubGlobal(
    "crypto",
    {
      getRandomValues: (arr: Uint8Array) => {
        arr.fill(7);
        return arr;
      },
      subtle: {
        digest: async () => new Uint8Array(32).fill(9).buffer,
      },
    },
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  sessionStorage.clear();
});

describe("token storage", () => {
  it("saves loads and clears tokens", () => {
    expect(loadTokens()).toBeNull();
    saveTokens({ accessToken: "a", expiresAt: 1 });
    expect(loadTokens()?.accessToken).toBe("a");
    sessionStorage.setItem("ops-console.tokens", "{bad");
    expect(loadTokens()).toBeNull();
    clearTokens();
    expect(sessionStorage.getItem("ops-console.tokens")).toBeNull();
  });
});

describe("beginLogin / logout", () => {
  it("redirects to authorize and logout endpoints", async () => {
    await beginLogin(config);
    expect(window.location.href).toContain("/protocol/openid-connect/auth?");
    expect(sessionStorage.getItem("ops-console.pkce")).toBeTruthy();

    await logout(config);
    expect(window.location.href).toContain("/protocol/openid-connect/logout?");
  });
});

describe("completeLoginIfNeeded", () => {
  it("returns stored tokens when no code", async () => {
    saveTokens({ accessToken: "stored", expiresAt: 9 });
    stubLocation("http://localhost:8085/");
    await expect(completeLoginIfNeeded(config)).resolves.toMatchObject({
      accessToken: "stored",
    });
  });

  it("exchanges code for tokens", async () => {
    sessionStorage.setItem("ops-console.pkce", "verifier");
    stubLocation("http://localhost:8085/?code=abc&session_state=s&iss=x");
    const replaceState = vi.spyOn(window.history, "replaceState").mockImplementation(() => {
      stubLocation("http://localhost:8085/");
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({
          access_token: "new",
          refresh_token: "r",
          expires_in: 60,
        }),
      }),
    );
    const tokens = await completeLoginIfNeeded(config);
    expect(tokens?.accessToken).toBe("new");
    expect(replaceState).toHaveBeenCalled();
    expect(sessionStorage.getItem("ops-console.pkce")).toBeNull();
  });

  it("errors without verifier or on failed exchange", async () => {
    stubLocation("http://localhost:8085/?code=abc");
    await expect(completeLoginIfNeeded(config)).rejects.toThrow("Missing PKCE verifier");

    sessionStorage.setItem("ops-console.pkce", "v");
    stubLocation("http://localhost:8085/?code=abc");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 400 }));
    await expect(completeLoginIfNeeded(config)).rejects.toThrow("Token exchange failed");
  });
});
