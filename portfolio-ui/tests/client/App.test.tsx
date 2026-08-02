import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../src/client/App";

const fetchPublicConfig = vi.fn();
const fetchClients = vi.fn();
const fetchAsOfDates = vi.fn();
const fetchPortfolio = vi.fn();
const beginLogin = vi.fn();
const completeLoginIfNeeded = vi.fn();
const logout = vi.fn();
const loadTokens = vi.fn();

vi.mock("../../src/client/api", () => ({
  fetchPublicConfig: (...args: unknown[]) => fetchPublicConfig(...args),
  fetchClients: (...args: unknown[]) => fetchClients(...args),
  fetchAsOfDates: (...args: unknown[]) => fetchAsOfDates(...args),
  fetchPortfolio: (...args: unknown[]) => fetchPortfolio(...args),
}));

vi.mock("../../src/client/auth", () => ({
  beginLogin: (...args: unknown[]) => beginLogin(...args),
  completeLoginIfNeeded: (...args: unknown[]) => completeLoginIfNeeded(...args),
  logout: (...args: unknown[]) => logout(...args),
  loadTokens: (...args: unknown[]) => loadTokens(...args),
}));

describe("App", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    loadTokens.mockReturnValue(null);
    fetchPublicConfig.mockResolvedValue({
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: true,
    });
    fetchClients.mockResolvedValue([
      {
        clientId: "CLT-1",
        firstName: "Ada",
        lastName: "King",
        email: "ada@example.com",
      },
    ]);
    fetchAsOfDates.mockResolvedValue(["2026-08-02"]);
    fetchPortfolio.mockResolvedValue({
      clientId: "CLT-1",
      asOfDate: "2026-08-02",
      holdings: [
        {
          clientId: "CLT-1",
          firstName: "Ada",
          lastName: "King",
          email: "ada@example.com",
          advisorId: "ADV-1",
          asOfDate: "2026-08-02",
          accountId: "ACC-1",
          accountType: "INDIVIDUAL",
          custodian: "Apex",
          accountStatus: "ACTIVE",
          cashBalance: "1000",
          accountTotalValue: "5000",
          accountVersion: 1,
          securityId: 1,
          quantity: "10",
          price: "400",
          marketValue: "4000",
          costBasis: "3500",
          holdingVersion: 1,
          eventTimestamp: "2026-08-02T12:00:00Z",
          ticker: "VTI",
          cusip: "922908769",
          securityDescription: "ETF",
          assetClass: "US_EQUITY",
        },
      ],
    });
  });

  it("loads holdings for the selected client and date", async () => {
    const user = userEvent.setup();
    render(<App />);

    await screen.findByLabelText("Client");
    await waitFor(() => expect(fetchAsOfDates).toHaveBeenCalled());

    await user.click(screen.getByRole("button", { name: "Load" }));
    expect(await screen.findByText("VTI")).toBeTruthy();
    expect(fetchPortfolio).toHaveBeenCalled();
  });

  it("shows sign-in when auth is required and no tokens", async () => {
    fetchPublicConfig.mockResolvedValue({
      keycloakIssuer: "http://localhost:8083/realms/farther",
      keycloakClientId: "portfolio-ui",
      authDisabled: false,
    });
    completeLoginIfNeeded.mockResolvedValue(null);
    render(<App />);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeTruthy();
  });
});
