import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../src/client/App";
import { sampleOverview } from "../helpers";

vi.mock("../../src/client/api", () => ({
  fetchPublicConfig: vi.fn(),
  fetchOverview: vi.fn(),
}));

vi.mock("../../src/client/auth", async () => {
  const actual = await vi.importActual<typeof import("../../src/client/auth")>(
    "../../src/client/auth",
  );
  return {
    ...actual,
    beginLogin: vi.fn(async () => undefined),
    logout: vi.fn(async () => undefined),
    completeLoginIfNeeded: vi.fn(async () => null),
    loadTokens: vi.fn(() => null),
  };
});

import { fetchOverview, fetchPublicConfig } from "../../src/client/api";
import { beginLogin, completeLoginIfNeeded, loadTokens } from "../../src/client/auth";

afterEach(() => {
  vi.restoreAllMocks();
  vi.mocked(fetchPublicConfig).mockReset();
  vi.mocked(fetchOverview).mockReset();
  vi.mocked(completeLoginIfNeeded).mockReset();
  vi.mocked(loadTokens).mockReset();
  vi.mocked(beginLogin).mockReset();
});

describe("App", () => {
  it("shows sign-in when auth required and no tokens", async () => {
    vi.mocked(fetchPublicConfig).mockResolvedValue({
      keycloakIssuer: "http://kc",
      keycloakClientId: "ops-console",
      authDisabled: false,
    });
    vi.mocked(completeLoginIfNeeded).mockResolvedValue(null);
    vi.mocked(loadTokens).mockReturnValue(null);

    render(<App />);
    expect(await screen.findByText("Farther Ops Console")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(beginLogin).toHaveBeenCalled();
  });

  it("renders overview when auth disabled", async () => {
    vi.mocked(fetchPublicConfig).mockResolvedValue({
      keycloakIssuer: "http://kc",
      keycloakClientId: "ops-console",
      authDisabled: true,
    });
    vi.mocked(fetchOverview).mockResolvedValue(sampleOverview());
    vi.mocked(loadTokens).mockReturnValue(null);

    render(<App />);
    await waitFor(() => expect(screen.getByText("Arrival")).toBeTruthy());
    expect(screen.getByText("Staging")).toBeTruthy();
    expect(screen.getByText("Kafka")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(fetchOverview).toHaveBeenCalled();
  });

  it("surfaces boot errors", async () => {
    vi.mocked(fetchPublicConfig).mockRejectedValue(new Error("config down"));
    vi.mocked(loadTokens).mockReturnValue(null);
    render(<App />);
    expect(await screen.findByText("config down")).toBeTruthy();
  });
});
