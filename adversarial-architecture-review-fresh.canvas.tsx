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

export default function AdversarialArchitectureReviewFresh() {
  return (
    <Stack gap={24}>
      <Stack gap={8}>
        <H1>Adversarial architecture review</H1>
        <Text tone="secondary">
          farther-be · brand-new pass · Claude Opus 5 · grounded in current code · Aug 2026
        </Text>
      </Stack>

      <Callout tone="warning">
        Demo ship — yes, confidently. Production ship — no. Outbox hand-off, layered idempotency,
        and day-scoped versioning are interview-strong; rigor is thinner where risk actually lives
        (shared reference-entity races, stager terminal FAILED, CI never touches Postgres).
      </Callout>

      <Grid columns={4} gap={12}>
        <Stat value="82" label="Score / 100" tone="success" />
        <Stat value="0" label="Open P0" tone="success" />
        <Stat value="4" label="Open P1" tone="danger" />
        <Stat value="8" label="Open P2 (top)" />
      </Grid>

      <Row gap={8} wrap>
        <Pill tone="success" active>
          Ship demo
        </Pill>
        <Pill tone="deleted" active>
          Ship production
        </Pill>
        <Pill>Accepted risks honored</Pill>
        <Pill>163 Java tests verified green</Pill>
      </Row>

      <Divider />

      <H2>Score by dimension</H2>
      <Text weight="semibold">Earned vs possible (points)</Text>
      <BarChart
        categories={[
          "Integrity",
          "Reliability",
          "Idempotency",
          "Concurrency",
          "Testing",
          "Security",
          "Operability",
          "Docs",
        ]}
        series={[
          {
            name: "Earned (points)",
            data: [16, 14, 10, 9, 8, 8, 6, 11],
            tone: "info",
          },
          {
            name: "Possible (points)",
            data: [18, 18, 10, 13, 15, 10, 12, 12],
            tone: "neutral",
          },
        ]}
        height={220}
        yMax={20}
      />
      <Text tone="secondary" size="small">
        Source: fresh adversarial pass · Y-axis: points · total 82/100
      </Text>

      <Table
        headers={["Dimension", "Score", "Cap"]}
        rows={[
          [
            "Data integrity & write model",
            "16 / 18",
            "One-file-one-TX solid; shared advisor/security race",
          ],
          [
            "Reliability & failure handling",
            "14 / 18",
            "Owner-guarded mark excellent; stager FAILED is a dead end",
          ],
          ["Idempotency & dedupe", "10 / 10", "Four layers complete"],
          [
            "Concurrency & scale-out",
            "9 / 13",
            "SKIP LOCKED + leases; reference-entity contention",
          ],
          [
            "Testing & quality-gate integrity",
            "8 / 15",
            "Gates real but against mocked SQL; ops-console excludes hottest files",
          ],
          [
            "Security & auth",
            "8 / 10",
            "Jail + PKCE + roles; accepted no-audience",
          ],
          [
            "Operability & observability",
            "6 / 12",
            "Strong ops tables; no metrics/MDC/actor attribution",
          ],
          [
            "Design judgment & docs",
            "11 / 12",
            "Zero eval/doc drift; one inaccurate coverage claim",
          ],
          ["Total", "82 / 100", "Demo yes · production no"],
        ]}
      />

      <Divider />

      <H2>Open P1 (4)</H2>
      <Table
        headers={["ID", "Finding", "Evidence"]}
        rows={[
          [
            "P1-1",
            "Shared advisor/security insert is read-then-insert (no ON CONFLICT) — concurrent ETL can burn attempts and TRANSIENT_EXHAUSTED DLQ valid feeds",
            "PortfolioLoadService.upsertAdvisor / resolveSecurity; security_current_cusip_ticker_uq",
          ],
          [
            "P1-2",
            "Stager treats every staging IOException as poison → markFailed in ~7.5s; no ops-console retry for FAILED webhooks",
            "StagingScheduler.handleUnzipFailure; maxUnzipAttempts=3",
          ],
          [
            "P1-3",
            "CI never executes Postgres — repositories mock JdbcTemplate; schema/view/triggers/SKIP LOCKED ungated",
            "No Testcontainers; harness.yml = ruff+pytest only",
          ],
          [
            "P1-4",
            "ops-console coverage excludes resubmit/monitor/ingest/DlqPage while docs claim broader UI/server coverage",
            "vitest.config.ts exclude; AGENTS.md gate claim",
          ],
        ]}
        rowTone={["danger", "danger", "danger", "warning"]}
      />
      <Text tone="secondary" size="small">
        P1-1 is outside the accepted “no per-client advisory lock” risk — advisors/securities are
        shared across clients by construction.
      </Text>

      <H2>Open P2 (selected)</H2>
      <Table
        headers={["Finding", "Why"]}
        rows={[
          [
            "Closed / flat accounts invisible in v_client_holding",
            "Inner join on holdings; UI reads only the view",
          ],
          [
            "DLQ resubmit success inferred by client+time heuristic",
            "Concurrent unrelated feed can flip PROCESSED; no event_id lineage",
          ],
          [
            "No operator attribution on DLQ mutations",
            "Auth user unused; no repaired_by column",
          ],
          [
            "No *.json allowlist on zip entries",
            "Stray files become feed_file / DLQ noise",
          ],
          [
            "Stager claims LIMIT 1 @ 2.5s — asymmetric with ETL drain",
            "Claim latency alone can breach 30s SLO under backlog",
          ],
          [
            "Stolen claim logged as unknown failure",
            "IllegalStateException burns unknownRetry budget",
          ],
          [
            "Unsized Hikari vs max_connections (theoretical)",
            "Demoted earlier; still P2 headroom math",
          ],
          [
            "Unbounded DLQ payload capture",
            "Files.readString into ops.feed_dlq.payload",
          ],
        ]}
      />

      <Divider />

      <Grid columns={2} gap={16}>
        <Card>
          <CardHeader>Top strengths</CardHeader>
          <CardBody>
            <Stack gap={8}>
              <Text>Load + markProcessed in one owner-guarded TX</Text>
              <Text>Four-layer idempotency (path, event_id, coords, payload SHA)</Text>
              <Text>Integrity before accept, again before stage</Text>
              <Text>Day-scoped account/holding versioning + PIT view</Text>
              <Text>Poison/transient/unknown taxonomy with attempt budgets</Text>
              <Text>Docs match 42 golden eval IDs exactly</Text>
            </Stack>
          </CardBody>
        </Card>
        <Card>
          <CardHeader>Accepted risks (verified, not open)</CardHeader>
          <CardBody>
            <Stack gap={8}>
              <Text>No per-client ETL lock; SCD2 processing time</Text>
              <Text>CREATE-only DDL / volume wipe</Text>
              <Text>Zip expand + staging readAllBytes under ingest cap</Text>
              <Text>Issuer-only JWT; unknown JSON ignored</Text>
              <Text>Mesh deferred; no field-level PII crypto</Text>
            </Stack>
          </CardBody>
        </Card>
      </Grid>

      <Divider />

      <H2>Path to 85+</H2>
      <Table
        headers={["Change", "Est."]}
        rows={[
          ["ON CONFLICT / advisory lock for advisor + security upserts", "+4"],
          ["Testcontainers CI tier on schema, view, concurrent shared CUSIP", "+4"],
          ["Stager transient vs poison + FAILED retry API", "+3"],
          ["ops-console bring excluded files under test + event_id lineage", "+2"],
          ["Actor columns on DLQ mutations", "+1"],
          ["Read model for closed/flat accounts", "+1"],
        ]}
      />

      <H3>Verdict</H3>
      <Text>
        Cap is a pattern: gates are strong where measurement is easy (mocked Java) and thinner
        where risk lives (shared reference entities, stager terminal states, real SQL). Fix P1-1
        through P1-3 → ~88 with honest remaining gaps.
      </Text>
    </Stack>
  );
}
