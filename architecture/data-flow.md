# End-to-end data flow (detailed)

Service ports, volumes, ops tables, and control-plane edges for the compose stack. For a short conceptual overview, see the [root README](../README.md#end-to-end-data-flow). Design rationale: [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md).

```mermaid
flowchart LR
  subgraph HarnessUI["Harness UI :8081"]
    H[Generate zip / evals / load / stress]
  end

  subgraph Landing["Landing volume"]
    Z["/farther-feed/landing/*.zip"]
  end

  subgraph Ingest["ingest-api :8080"]
    W[Webhook + checksum]
  end

  subgraph OpsDB["farther.ops"]
    WE[(ops.webhook_event)]
    FF[(ops.feed_file)]
    PA[(ops.feed_payload_applied)]
    DLQ[(ops.feed_dlq)]
  end

  subgraph StagerSvc["stager ×2 :8090–8091"]
    S[Claim · unzip · record]
  end

  subgraph Staging["Staging volume"]
    ST["/farther-feed/staging/{zip}/"]
  end

  subgraph EtlSvc["etl ×4 :8086–8089"]
    E[Claim outbox · parse · versioned load]
  end

  subgraph PortDB["farther.portfolio"]
    P[(portfolio.* write model)]
    V[["v_client_holding"]]
  end

  subgraph OpsUI["Ops Console :8085"]
    O[Arrival · Staging · Outbox · DLQ]
  end

  subgraph PortUI["Portfolio UI :8095"]
    U[Client · as-of date · Load]
  end

  H -->|write zip| Z
  H -->|POST webhook| W
  W -->|ACCEPTED| WE
  WE -->|claim| S
  Z -->|read zip| S
  S -->|extract| ST
  S -->|unprocessed coordinates| FF
  S -->|PROCESSED / FAILED| WE
  FF -->|SKIP LOCKED batch 50| E
  ST -->|read JSON| E
  E -->|SHA-256| PA
  E -->|processed_at / DLQ| FF
  E -->|poison / exhausted| DLQ
  E --> P
  P --> V
  O -.->|metrics| WE
  O -.->|metrics / lag| FF
  O -.->|DLQ / requeue| DLQ
  O -.->|counts| P
  U -->|query| V
```

**Happy path in words:** harness writes a zip and POSTs a webhook → ingest verifies SHA-256 (path must be under landing root) and inserts `ACCEPTED` (duplicate `event_id` + same path → idempotent `202`) → stager claims, re-verifies checksum, unzips, writes unprocessed `feed_file` rows, marks `PROCESSED` → etl claims outbox rows (`SKIP LOCKED`, batch 50 / lease 60s), records payload SHA-256 (duplicate → mark processed, no DLQ), loads versioned portfolio rows (per-account holdings are a full snapshot: positions absent from the feed are closed), and sets `processed_at` (or durable DLQ) → Portfolio UI reads `portfolio.v_client_holding` for a chosen client and as-of date. Ops Console surfaces arrival/staging/outbox lag and a DLQ page (repair/resubmit/requeue).
