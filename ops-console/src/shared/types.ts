export type WebhookStatus = "ACCEPTED" | "PROCESSING" | "PROCESSED" | "FAILED";

export type ArrivalSnapshot = {
  byStatus: Record<WebhookStatus, number>;
  total: number;
  last1h: number;
  last24h: number;
  oldestAcceptedAgeSeconds: number | null;
  oldestProcessingAgeSeconds: number | null;
  recent: ArrivalEvent[];
  failed: ArrivalFailedEvent[];
};

export type ArrivalEvent = {
  id: number;
  eventId: string;
  status: WebhookStatus;
  source: string;
  absolutePath: string;
  owner: string | null;
  claimedAt: string | null;
  recordedAt: string;
  attemptCount: number;
  lastError: string | null;
};

export type ArrivalFailedEvent = {
  id: number;
  eventId: string;
  absolutePath: string;
  attemptCount: number;
  lastError: string | null;
  failedAt: string | null;
  recordedAt: string;
};

export type StagingSnapshot = {
  feedFileTotal: number;
  feedFileLast1h: number;
  feedFileLast24h: number;
  distinctZips: number;
  processingClaims: number;
  recent: StagingFile[];
};

export type StagingFile = {
  id: number;
  eventId: string;
  zipFileName: string;
  fileName: string;
  clientId: string;
  absolutePath: string;
  recordedAt: string;
};

export type PartitionOffset = {
  partition: number;
  endOffset: string;
};

export type ConsumerGroupLag = {
  groupId: string;
  lag: number;
  partitions: Array<{
    partition: number;
    endOffset: string;
    committedOffset: string | null;
    lag: number;
  }>;
};

export type KafkaSnapshot = {
  topic: string;
  connectorName: string;
  connectorState: string | null;
  taskState: string | null;
  maxFeedFileId: number;
  jdbcIncrementingOffset: number | null;
  /** Approx unpublished feed_file rows (see computePublishLag). */
  publishLag: number;
  partitionEndOffsets: PartitionOffset[];
  topicMessages: number;
  consumerGroups: ConsumerGroupLag[];
  /** Sum of consumer group lags (0 when no ETL consumers yet). */
  consumerLagTotal: number;
};

export type PortfolioClientRow = {
  clientId: string;
  advisorId: string;
  versionNumber: number;
  firstName: string;
  lastName: string;
  eventTimestamp: string;
  inAt: string;
};

export type PortfolioSnapshot = {
  currentAdvisors: number;
  currentClients: number;
  currentAccounts: number;
  currentHoldings: number;
  currentSecurities: number;
  clientsLast1h: number;
  clientsLast24h: number;
  recent: PortfolioClientRow[];
};

export type OverviewSnapshot = {
  generatedAt: string;
  arrival: ArrivalSnapshot;
  staging: StagingSnapshot;
  kafka: KafkaSnapshot;
  portfolio: PortfolioSnapshot;
};
