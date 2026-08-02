import type { ClientOption, PortfolioResponse } from "../shared/types";
import type { PublicConfig, Tokens } from "./auth";

function authHeaders(tokens: Tokens | null, authDisabled: boolean): HeadersInit {
  const headers: HeadersInit = {};
  if (!authDisabled) {
    if (!tokens?.accessToken) {
      throw new Error("not_authenticated");
    }
    headers.Authorization = `Bearer ${tokens.accessToken}`;
  }
  return headers;
}

async function handle(res: Response, label: string): Promise<void> {
  if (res.status === 401) {
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    throw new Error(`${label} ${res.status}`);
  }
}

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const res = await fetch("/api/config");
  if (!res.ok) {
    throw new Error(`config ${res.status}`);
  }
  return res.json() as Promise<PublicConfig>;
}

export async function fetchClients(
  tokens: Tokens | null,
  authDisabled: boolean,
): Promise<ClientOption[]> {
  const res = await fetch("/api/clients", {
    headers: authHeaders(tokens, authDisabled),
  });
  await handle(res, "clients");
  const json = (await res.json()) as { clients: ClientOption[] };
  return json.clients;
}

export async function fetchAsOfDates(
  tokens: Tokens | null,
  authDisabled: boolean,
  clientId: string,
): Promise<string[]> {
  const res = await fetch(`/api/clients/${encodeURIComponent(clientId)}/as-of-dates`, {
    headers: authHeaders(tokens, authDisabled),
  });
  await handle(res, "as-of-dates");
  const json = (await res.json()) as { asOfDates: string[] };
  return json.asOfDates;
}

export async function fetchPortfolio(
  tokens: Tokens | null,
  authDisabled: boolean,
  clientId: string,
  asOfDate: string,
): Promise<PortfolioResponse> {
  const params = new URLSearchParams({
    client_id: clientId,
    as_of_date: asOfDate,
  });
  const res = await fetch(`/api/portfolio?${params}`, {
    headers: authHeaders(tokens, authDisabled),
  });
  await handle(res, "portfolio");
  return res.json() as Promise<PortfolioResponse>;
}
