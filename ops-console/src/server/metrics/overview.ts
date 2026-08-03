import type { OverviewSnapshot } from "../../shared/types.js";
import type { Db } from "../db.js";
import { fetchArrivalSnapshot } from "./arrival.js";
import { fetchOutboxSnapshot } from "./outbox.js";
import { fetchPortfolioSnapshot } from "./portfolio.js";
import { fetchStagingSnapshot } from "./staging.js";

export async function fetchOverview(db: Db, portfolioDb: Db): Promise<OverviewSnapshot> {
  const [arrival, staging, outbox, portfolio] = await Promise.all([
    fetchArrivalSnapshot(db),
    fetchStagingSnapshot(db),
    fetchOutboxSnapshot(db),
    fetchPortfolioSnapshot(portfolioDb),
  ]);

  return {
    generatedAt: new Date().toISOString(),
    arrival,
    staging,
    outbox,
    portfolio,
  };
}
