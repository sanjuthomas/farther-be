import type { OverviewSnapshot } from "../shared/types";
import type { PublicConfig, Tokens } from "./auth";

export async function fetchPublicConfig(): Promise<PublicConfig> {
  const res = await fetch("/api/config");
  if (!res.ok) {
    throw new Error(`config ${res.status}`);
  }
  return res.json() as Promise<PublicConfig>;
}

export async function fetchOverview(
  tokens: Tokens | null,
  authDisabled: boolean,
): Promise<OverviewSnapshot> {
  const headers: HeadersInit = {};
  if (!authDisabled) {
    if (!tokens?.accessToken) {
      throw new Error("not_authenticated");
    }
    headers.Authorization = `Bearer ${tokens.accessToken}`;
  }
  const res = await fetch("/api/overview", { headers });
  if (res.status === 401) {
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    throw new Error(`overview ${res.status}`);
  }
  return res.json() as Promise<OverviewSnapshot>;
}
