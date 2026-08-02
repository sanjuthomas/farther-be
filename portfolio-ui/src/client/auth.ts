const STORAGE_KEY = "portfolio-ui.tokens";
const VERIFIER_KEY = "portfolio-ui.pkce";

export type Tokens = {
  accessToken: string;
  refreshToken?: string;
  expiresAt: number;
};

export type PublicConfig = {
  keycloakIssuer: string;
  keycloakClientId: string;
  authDisabled: boolean;
};

function randomString(bytes = 32): string {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return base64Url(arr);
}

function base64Url(data: ArrayBuffer | Uint8Array): string {
  const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
  let binary = "";
  for (const b of bytes) {
    binary += String.fromCharCode(b);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function sha256(input: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
  return base64Url(digest);
}

export function loadTokens(): Tokens | null {
  const raw = sessionStorage.getItem(STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    return JSON.parse(raw) as Tokens;
  } catch {
    return null;
  }
}

export function saveTokens(tokens: Tokens): void {
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(tokens));
}

export function clearTokens(): void {
  sessionStorage.removeItem(STORAGE_KEY);
  sessionStorage.removeItem(VERIFIER_KEY);
}

export async function beginLogin(config: PublicConfig): Promise<void> {
  const verifier = randomString(48);
  const challenge = await sha256(verifier);
  sessionStorage.setItem(VERIFIER_KEY, verifier);
  const redirectUri = `${window.location.origin}/`;
  const params = new URLSearchParams({
    client_id: config.keycloakClientId,
    redirect_uri: redirectUri,
    response_type: "code",
    scope: "openid",
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  window.location.href = `${config.keycloakIssuer}/protocol/openid-connect/auth?${params}`;
}

export async function completeLoginIfNeeded(config: PublicConfig): Promise<Tokens | null> {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  if (!code) {
    return loadTokens();
  }
  const verifier = sessionStorage.getItem(VERIFIER_KEY);
  if (!verifier) {
    throw new Error("Missing PKCE verifier");
  }
  const redirectUri = `${window.location.origin}/`;
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: config.keycloakClientId,
    code,
    redirect_uri: redirectUri,
    code_verifier: verifier,
  });
  const res = await fetch(`${config.keycloakIssuer}/protocol/openid-connect/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });
  if (!res.ok) {
    throw new Error(`Token exchange failed (${res.status})`);
  }
  const json = (await res.json()) as {
    access_token: string;
    refresh_token?: string;
    expires_in: number;
  };
  const tokens: Tokens = {
    accessToken: json.access_token,
    refreshToken: json.refresh_token,
    expiresAt: Date.now() + json.expires_in * 1000,
  };
  saveTokens(tokens);
  sessionStorage.removeItem(VERIFIER_KEY);
  url.searchParams.delete("code");
  url.searchParams.delete("session_state");
  url.searchParams.delete("iss");
  window.history.replaceState({}, "", url.pathname);
  return tokens;
}

export async function logout(config: PublicConfig): Promise<void> {
  clearTokens();
  const params = new URLSearchParams({
    client_id: config.keycloakClientId,
      post_logout_redirect_uri: `${window.location.origin}/`,
  });
  window.location.href = `${config.keycloakIssuer}/protocol/openid-connect/logout?${params}`;
}
