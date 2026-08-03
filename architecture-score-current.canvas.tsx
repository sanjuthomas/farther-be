import {
  Callout,
  Card,
  CardBody,
  CardHeader,
  Divider,
  Grid,
  H1,
  H2,
  H3,
  Pill,
  Row,
  Stack,
  Stat,
  Table,
  Text,
  BarChart,
} from "cursor/canvas";

export default function ArchitectureScoreCurrent() {
  return (
    <Stack gap={24}>
      <Stack gap={8}>
        <H1>Architecture score recompute</H1>
        <Text tone="secondary">
          farther-be · after accepting P1-A/C/D · Aug 2026
        </Text>
      </Stack>

      <Callout tone="success">
        Open P1 count is 0 after product acceptance of CREATE-only DDL, zip/staging size
        envelope, and issuer-only JWT. Remaining pool-headroom note is P2 (theoretical), not a
        ship-blocker for this demo.
      </Callout>

      <Grid columns={4} gap={12}>
        <Stat value="79" label="Score / 100" tone="success" />
        <Stat value="+6" label="Delta vs prior 73" tone="success" />
        <Stat value="0" label="Open P0" tone="success" />
        <Stat value="0" label="Open P1" tone="success" />
      </Grid>

      <Row gap={8} wrap>
        <Pill tone="success" active>
          Ship demo
        </Pill>
        <Pill>P1-A/C/D accepted</Pill>
        <Pill>P1-B demoted → P2</Pill>
        <Pill>42 golden evals pinned</Pill>
      </Row>

      <Divider />

      <H2>Score by dimension</H2>
      <Text weight="semibold">Architecture dimensions — earned vs possible</Text>
      <BarChart
        categories={[
          "Integrity",
          "Delivery",
          "Failure",
          "Concurrency",
          "Security",
          "Operability",
          "Performance",
          "Testing",
        ]}
        series={[
          {
            name: "Earned (points)",
            data: [16, 14, 12, 8, 7, 8, 6, 8],
            tone: "info",
          },
          {
            name: "Possible (points)",
            data: [18, 16, 14, 12, 10, 12, 10, 8],
            tone: "neutral",
          },
        ]}
        height={220}
        yMax={20}
      />
      <Text tone="secondary" size="small">
        Source: recompute after accepted risks · Y-axis: points · total 79/100
      </Text>

      <Table
        headers={["Dimension", "Score", "Notes"]}
        rows={[
          [
            "Data integrity & versioned model",
            "16 / 18",
            "+1 unknown JSON fields dropped is by design (forward-compat)",
          ],
          ["Delivery semantics", "14 / 16", "Unchanged"],
          [
            "Failure handling",
            "12 / 14",
            "+1 staging OOM accepted under ingest zip cap",
          ],
          ["Concurrency & coordination", "8 / 12", "Unchanged"],
          [
            "Security & auth",
            "7 / 10",
            "+1 audience deferred as accepted demo risk",
          ],
          [
            "Operability",
            "8 / 12",
            "+2 CREATE-only DDL intentional for demo resets",
          ],
          ["Performance vs SLO", "6 / 10", "Pool note demoted to P2"],
          ["Testing & quality gates", "8 / 8", "Full"],
          ["Total", "79 / 100", "Demo-ready; open P1 = 0"],
        ]}
      />

      <Divider />

      <H2>Closed / accepted P1s</H2>
      <Table
        headers={["ID", "Disposition", "Rationale"]}
        rows={[
          [
            "P1-A",
            "Accepted",
            "Demo resets wipe volume; CREATE-only DDL by design — consolidate changes into CREATE, no ALTER trail",
          ],
          [
            "P1-C",
            "Accepted",
            "Zip expand + staging readAllBytes accepted under INGEST_MAX_ZIP_BYTES + 1GiB replica envelope",
          ],
          [
            "P1-D",
            "Accepted",
            "Issuer + role gate enough for single-realm local Keycloak; no per-service audience",
          ],
          [
            "P1-B",
            "Demoted → P2",
            "Theoretical Hikari idle capacity vs max_connections — not an observed demo failure",
          ],
        ]}
        rowTone={["success", "success", "success", "neutral"]}
      />

      <H2>What P1-B actually was</H2>
      <Text>
        Not a invented product bug — capacity arithmetic from library defaults. HikariCP defaults
        maximumPoolSize=10 (and minimumIdle=10). Compose runs 4 ETL + 2 stager + 1 ingest-api JVM
        datasources ≈ 70 reserved idle slots, plus ops-console (2× max 5) and portfolio-ui (pg.Pool
        default max 10) ≈ 90, against stock Postgres max_connections=100. That is headroom math under
        worst-case idle reservation, not a measured outage. For this demo load it is P2 at most.
      </Text>

      <H2>Open P2 (selected)</H2>
      <Table
        headers={["Finding", "Why it matters"]}
        rows={[
          [
            "Hikari/pg pool defaults vs max_connections (ex-P1-B)",
            "Theoretical under full idle reservation; tune if stress shows FATAL too many clients",
          ],
          [
            "Idempotent 202 depends on unique-violation reporting order",
            "Prefer SQLSTATE + constraint name",
          ],
          [
            "No filesystem fencing between stagers on reclaim",
            "Second unzip can delete tree first is still writing",
          ],
          [
            "Batch claim of 20 with per-row heartbeat only",
            "Tail rows stealable after 60s",
          ],
          [
            "N+1 holding version inserts vs documented worst-case SLO",
            "Thousands of round trips per large client file",
          ],
        ]}
      />

      <Divider />

      <Grid columns={2} gap={16}>
        <Card>
          <CardHeader>Still credited strengths</CardHeader>
          <CardBody>
            <Stack gap={8}>
              <Text>Single-DB load + outbox mark in one TX</Text>
              <Text>Payload SHA-256 dedupe</Text>
              <Text>Path jail + checksum before persist</Text>
              <Text>event_id idempotent 202</Text>
              <Text>42 golden evals pinned to contracts</Text>
            </Stack>
          </CardBody>
        </Card>
        <Card>
          <CardHeader>Accepted risks (full set)</CardHeader>
          <CardBody>
            <Stack gap={8}>
              <Text>CREATE-only DDL / volume wipe resets</Text>
              <Text>No per-client ETL lock; SCD2 processing time</Text>
              <Text>Zip expand + staging readAllBytes envelope</Text>
              <Text>Issuer-only JWT (no audience)</Text>
              <Text>Unknown feed JSON fields ignored (forward-compat)</Text>
              <Text>Observability mesh deferred; no field-level PII crypto</Text>
            </Stack>
          </CardBody>
        </Card>
      </Grid>

      <H3>Verdict</H3>
      <Text>
        Interview demo: ship. Open P1 = 0 under documented demo assumptions. Remaining work is P2
        polish (pools if stress proves it, SQLSTATE classification, batch writes, FS fencing).
      </Text>
    </Stack>
  );
}
