import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  groupHoldingsByAccount,
  HoldingsTable,
} from "../../src/client/components/HoldingsTable";
import type { HoldingRow, PortfolioResponse } from "../../src/shared/types";

function holding(overrides: Partial<HoldingRow> & Pick<HoldingRow, "accountId" | "ticker" | "securityId">): HoldingRow {
  return {
    clientId: "CLT-1",
    firstName: "Ada",
    lastName: "King",
    email: "ada@example.com",
    advisorId: "ADV-1",
    asOfDate: "2026-08-02",
    accountType: "INDIVIDUAL",
    custodian: "Apex",
    accountStatus: "ACTIVE",
    cashBalance: "1000.00",
    accountTotalValue: "5000.00",
    accountVersion: 1,
    quantity: "10",
    price: "400",
    marketValue: "4000",
    costBasis: "3500",
    holdingVersion: 1,
    eventTimestamp: "2026-08-02T12:00:00.000Z",
    cusip: "922908769",
    securityDescription: "Vanguard",
    assetClass: "US_EQUITY",
    ...overrides,
  };
}

const sample: PortfolioResponse = {
  clientId: "CLT-1",
  asOfDate: "2026-08-02",
  holdings: [
    holding({ accountId: "ACC-2", ticker: "BND", securityId: 2, cusip: "921937835" }),
    holding({ accountId: "ACC-1", ticker: "VTI", securityId: 9 }),
    holding({
      accountId: "ACC-1",
      ticker: "VXUS",
      securityId: 3,
      cusip: "922042775",
      accountType: "INDIVIDUAL",
    }),
  ],
};

describe("groupHoldingsByAccount", () => {
  it("groups and sorts by account id", () => {
    const groups = groupHoldingsByAccount(sample.holdings);
    expect(groups.map((g) => g.accountId)).toEqual(["ACC-1", "ACC-2"]);
    expect(groups[0].holdings).toHaveLength(2);
    expect(groups[1].holdings).toHaveLength(1);
  });
});

describe("HoldingsTable", () => {
  it("renders one pane per account", () => {
    render(<HoldingsTable portfolio={sample} />);
    expect(screen.getByRole("heading", { name: "ACC-1" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "ACC-2" })).toBeTruthy();
    expect(screen.getByText("VTI")).toBeTruthy();
    expect(screen.getByText("BND")).toBeTruthy();
    expect(screen.getAllByText("Cash")).toHaveLength(2);
  });

  it("formats quantity with at most two decimal places", () => {
    render(
      <HoldingsTable
        portfolio={{
          clientId: "CLT-1",
          asOfDate: "2026-08-02",
          holdings: [
            holding({
              accountId: "ACC-1",
              ticker: "FRAC",
              securityId: 7,
              quantity: "12.9900000000",
            }),
            holding({
              accountId: "ACC-1",
              ticker: "WHOLE",
              securityId: 8,
              quantity: "25.0000000000",
            }),
          ],
        }}
      />,
    );
    expect(screen.getByText("12.99")).toBeTruthy();
    expect(screen.getByText("25")).toBeTruthy();
    expect(screen.queryByText("12.9900000000")).toBeNull();
    expect(screen.queryByText("25.0000000000")).toBeNull();
  });

  it("passes through non-numeric money and quantity values", () => {
    render(
      <HoldingsTable
        portfolio={{
          clientId: "CLT-1",
          asOfDate: "2026-08-02",
          holdings: [
            holding({
              accountId: "ACC-1",
              ticker: "BAD",
              securityId: 9,
              quantity: "n/a",
              price: "n/a",
              marketValue: "n/a",
              costBasis: "n/a",
              cashBalance: "n/a",
              accountTotalValue: "n/a",
            }),
          ],
        }}
      />,
    );
    expect(screen.getAllByText("n/a").length).toBeGreaterThanOrEqual(4);
  });

  it("renders empty state", () => {
    render(
      <HoldingsTable
        portfolio={{ clientId: "CLT-1", asOfDate: "2026-08-02", holdings: [] }}
      />,
    );
    expect(screen.getByText(/No holdings for CLT-1/)).toBeTruthy();
  });
});
