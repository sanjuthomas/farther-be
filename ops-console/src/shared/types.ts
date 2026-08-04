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

export type OutboxSkipRow = {
  id: number;
  clientId: string;
  fileName: string;
  payloadChecksum: string | null;
  processedAt: string;
};

export type OutboxSnapshot = {
  maxFeedFileId: number;
  feedFileTotal: number;
  /** Rows in ops.feed_file with processed_at IS NULL. */
  unprocessedCount: number;
  /** Unprocessed rows currently claimed by an ETL instance. */
  claimedCount: number;
  /** Same as unprocessedCount — honest outbox backlog. */
  outboxLag: number;
  /** Intentional checksum skips in the last 24h (terminal_outcome = duplicate_payload). */
  duplicatePayloadLast24h: number;
  /** Most recent checksum skips (up to 10). */
  recentDuplicatePayload: OutboxSkipRow[];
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
  outbox: OutboxSnapshot;
  portfolio: PortfolioSnapshot;
};

/** Live (open) DLQ case — one row per dlq_id with out = CURRENT_OUT. */
export type DlqStatus = "NEW" | "REPAIRED" | "RESUBMITTED" | "PROCESSED" | "ERRORED";

export type DlqEntry = {
  id: number;
  dlqId: number;
  versionNumber: number;
  status: DlqStatus;
  recordedAt: string;
  clientId: string | null;
  eventId: string | null;
  webhookEventId: number | null;
  zipFileName: string | null;
  fileName: string | null;
  absolutePath: string | null;
  payload: string | null;
  errorCode: string;
  detail: string;
  attemptCount: number;
  resubmitEventId: string | null;
  relatedDlqId: number | null;
  /** preferred_username (or sub) of the last mutation actor; null for system-created NEW. */
  mutatedBy: string | null;
  inAt: string;
  outAt: string;
};

export type DlqVersionSummary = {
  versionNumber: number;
  status: DlqStatus;
  inAt: string;
  outAt: string;
  errorCode: string;
  relatedDlqId: number | null;
  mutatedBy: string | null;
  live: boolean;
};

export type DlqListSnapshot = {
  total: number;
  last1h: number;
  last24h: number;
  byStatus: Record<DlqStatus, number>;
  byErrorCode: Record<string, number>;
  entries: DlqEntry[];
};

export type DlqDetailSnapshot = {
  entry: DlqEntry;
  versions: DlqVersionSummary[];
};

export type DlqResubmitResult = {
  eventId: string;
  zipFileName: string;
  absolutePath: string;
  entries: DlqEntry[];
};
