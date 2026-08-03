import type { AppConfig } from "../src/server/config";
import type { OverviewSnapshot } from "../src/shared/types";

export function testConfig(overrides: Partial<AppConfig> = {}): AppConfig {
  return {
    port: 8085,
    databaseUrl: "postgresql://farther:farther@localhost:5433/farther_ops",
    portfolioDatabaseUrl: "postgresql://farther:farther@localhost:5433/farther",
    kafkaBootstrapServers: "kafka:29092",
    kafkaTopic: "portfolio",
    kafkaConsumerGroups: ["farther-etl"],
    connectUrl: "http://kafka-connect:8083",
    connectorName: "feed-file-connector",
    keycloakIssuer: "http://localhost:8083/realms/farther",
    keycloakJwksUri: "http://localhost:8083/realms/farther/protocol/openid-connect/certs",
    staticDir: null,
    authDisabled: true,
    feedLandingDir: "/tmp/farther-landing",
    ingestApiBaseUrl: "http://ingest-api:8080",
    resubmitMonitorIntervalMs: 5000,
    ...overrides,
  };
}

export function sampleOverview(): OverviewSnapshot {
  return {
    generatedAt: "2026-08-02T03:00:00.000Z",
    arrival: {
      byStatus: { ACCEPTED: 1, PROCESSING: 0, PROCESSED: 4, FAILED: 0 },
      total: 5,
      last1h: 2,
      last24h: 5,
      oldestAcceptedAgeSeconds: 12,
      oldestProcessingAgeSeconds: null,
      recent: [
        {
          id: 5,
          eventId: "evt-5",
          status: "ACCEPTED",
          source: "harness",
          absolutePath: "/farther-feed/landing/a.zip",
          owner: null,
          claimedAt: null,
          recordedAt: "2026-08-02T02:59:00.000Z",
          attemptCount: 0,
          lastError: null,
        },
      ],
      failed: [],
    },
    staging: {
      feedFileTotal: 12,
      feedFileLast1h: 3,
      feedFileLast24h: 12,
      distinctZips: 4,
      processingClaims: 0,
      recent: [
        {
          id: 12,
          eventId: "evt-4",
          zipFileName: "a.zip",
          fileName: "CLT-10001.json",
          clientId: "CLT-10001",
          absolutePath: "/farther-feed/staging/a.zip/CLT-10001.json",
          recordedAt: "2026-08-02T02:58:00.000Z",
        },
      ],
    },
    kafka: {
      topic: "portfolio",
      connectorName: "feed-file-connector",
      connectorState: "RUNNING",
      taskState: "RUNNING",
      maxFeedFileId: 12,
      jdbcIncrementingOffset: 12,
      publishLag: 0,
      partitionEndOffsets: [
        { partition: 0, endOffset: "4" },
        { partition: 1, endOffset: "3" },
      ],
      topicMessages: 7,
      consumerGroups: [],
      consumerLagTotal: 0,
    },
    portfolio: {
      currentAdvisors: 2,
      currentClients: 5,
      currentAccounts: 7,
      currentHoldings: 14,
      currentSecurities: 6,
      clientsLast1h: 1,
      clientsLast24h: 5,
      recent: [
        {
          clientId: "CLT-10001",
          advisorId: "ADV-0002",
          versionNumber: 1,
          firstName: "Client1",
          lastName: "Example",
          eventTimestamp: "2026-08-02T02:58:00.000Z",
          inAt: "2026-08-02T02:58:00.000Z",
        },
      ],
    },
  };
}
