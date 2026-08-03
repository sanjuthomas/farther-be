import type { OverviewSnapshot } from "../../shared/types.js";
import type { AppConfig } from "../config.js";
import type { Db } from "../db.js";
import type { KafkaMetricsClient } from "../kafka.js";
import { fetchArrivalSnapshot } from "./arrival.js";
import { fetchKafkaSnapshot } from "./kafka.js";
import { fetchPortfolioSnapshot } from "./portfolio.js";
import { fetchStagingSnapshot } from "./staging.js";

export async function fetchOverview(
  db: Db,
  portfolioDb: Db,
  kafka: KafkaMetricsClient,
  config: AppConfig,
): Promise<OverviewSnapshot> {
  const [arrival, staging, kafkaSnap, portfolio] = await Promise.all([
    fetchArrivalSnapshot(db),
    fetchStagingSnapshot(db),
    fetchKafkaSnapshot(db, kafka, config.kafkaTopic),
    fetchPortfolioSnapshot(portfolioDb),
  ]);

  return {
    generatedAt: new Date().toISOString(),
    arrival,
    staging,
    kafka: kafkaSnap,
    portfolio,
  };
}
