export type ClientOption = {
  clientId: string;
  firstName: string;
  lastName: string;
  email: string;
};

export type HoldingRow = {
  clientId: string;
  firstName: string;
  lastName: string;
  email: string;
  advisorId: string;
  asOfDate: string;
  accountId: string;
  accountType: string;
  custodian: string;
  accountStatus: string;
  cashBalance: string;
  accountTotalValue: string;
  accountVersion: number;
  securityId: number;
  quantity: string;
  price: string;
  marketValue: string;
  costBasis: string;
  holdingVersion: number;
  eventTimestamp: string;
  ticker: string;
  cusip: string;
  securityDescription: string;
  assetClass: string;
};

export type PortfolioResponse = {
  clientId: string;
  asOfDate: string;
  holdings: HoldingRow[];
};
