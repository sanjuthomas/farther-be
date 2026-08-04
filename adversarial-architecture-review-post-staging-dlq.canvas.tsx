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

export default function AdversarialArchitectureReviewPostStagingDlq() {
  return (
    <Stack gap={24}>
      <Stack gap={8}>
        <H1>Adversarial architecture review</H1>
        <Text tone="secondary">
          farther-be · post STAGING_FAILED + coverage gate · grounded in current code · Aug 2026
        </Text>
      </Stack>

      <Callout tone="success">
        Closed two prior P1s: stager terminal failures are no longer a dead end (DLQ + Retry
        staging), and ops-console coverage now measures the DLQ/resubmit surface at functions ≥
        80. Remaining production blockers are shared reference-entity races and CI that never
        executes Postgres.
      </Callout>

      <Grid columns={4} gap={12}>
        <Stat value="88" label="Score / 100" tone="success" />
        <Stat value="0" label="Open P0" tone="success" />
        <Stat value="2" label="Open P1" tone="warning" />
        <Stat value="+6" label="vs prior review (82)" tone="success" />
      </Grid>

      <Row gap={8} wrap>
        <Pill tone="success" active>
          Ship demo
        </Pill>
        <Pill tone="deleted" active>
          Ship production
        </Pill>
        <Pill tone="success" active>
          P1-2 closed
        </Pill>
        <Pill tone="success" active>
          P1-4 closed
        </Pill>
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
            data: [16, 15, 10, 9, 10, 8, 8, 12],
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
        Source: post-staging-DLQ adversarial pass · Y-axis: points · total 88/100 (was 82)
      </Text>

      <Table
        headers={["Dimension", "Score", "Delta", "Cap"]}
        rows={[
          [
            "Data integrity & write model",
            "16 / 18",
            "—",
            "One-TX + owner-guarded mark; STAGING_FILE_MISSING still terminal",
          ],
          [
            "Reliability & failure handling",
            "15 / 18",
            "+1",
            "FAILED + STAGING_FAILED + Retry staging; all IOExceptions still burn attempts",
          ],
          ["Idempotency & dedupe", "10 / 10", "—", "Path / event_id / coords / payload SHA"],
          [
            "Concurrency & scale-out",
            "9 / 13",
            "—",
            "SKIP LOCKED solid; advisor/security insert races remain",
          ],
          [
            "Testing & quality-gate integrity",
            "10 / 15",
            "+2",
            "DLQ surface under gate; CI still never runs SQL against Postgres",
          ],
          ["Security & auth", "8 / 10", "—", "Jail + PKCE; accepted no-audience"],
          [
            "Operability & observability",
            "8 / 12",
            "+2",
            "Retry staging in console; still no metrics/MDC/actor cols",
          ],
          ["Design judgment & docs", "12 / 12", "+1", "Gates, evals, and recovery verbs aligned"],
          ["Total", "88 / 100", "+6", "Demo yes · production no"],
        ]}
      />

      <Divider />

      <H2>Closed since prior review</H2>
      <Table
        headers={["Was", "Resolution", "Evidence"]}
        rows={[
          [
            "P1-2 Stager FAILED dead end",
            "STAGING_FAILED DLQ + POST /api/dlq/:id/retry-staging → ACCEPTED",
            "StagingFailureRecorder (TX); stagingRetry.ts; DlqPage Retry staging",
          ],
          [
            "P1-4 ops-console coverage excludes",
            "DlqPage/ingest/resubmit/monitor under gate; functions 80",
            "vitest.config.ts; 84 tests green at ≥80%",
          ],
        ]}
        rowTone={["success", "success"]}
      />

      <H2>Open P1 (2)</H2>
      <Table
        headers={["ID", "Finding", "Evidence"]}
        rows={[
          [
            "P1-1",
            "Shared advisor/security insert is read-then-insert (no ON CONFLICT) — concurrent ETL can burn attempts and TRANSIENT_EXHAUSTED DLQ valid feeds",
            "AdvisorRepository.insert; SecurityRepository insert; security_current_cusip_ticker_uq",
          ],
          [
            "P1-3",
            "CI never executes Postgres — repositories mock JdbcTemplate; schema/view/triggers/SKIP LOCKED ungated",
            "No Testcontainers; harness.yml = ruff+pytest only",
          ],
        ]}
        rowTone={["danger", "danger"]}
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
            "Stager burns attempts for all IOExceptions",
            "Corrupt zip vs sick staging volume share one path; Retry staging recovers but needs ops",
          ],
          [
            "STAGING_FILE_MISSING is terminal + no console verb",
            "Poison on first miss; Requeue/Retry staging ignore this code",
          ],
          [
            "Ops recovery actions not single-TX",
            "stagingRetry / outboxRequeue: reset then mark DLQ; mid-fail leaves stuck NEW",
          ],
          [
            "Repeated staging fails mint unlinked DLQ cases",
            "No related_dlq_id on second STAGING_FAILED (unlike resubmit ERRORED)",
          ],
          [
            "DLQ resubmit success = client+time heuristic",
            "Unrelated concurrent feed can flip PROCESSED",
          ],
          [
            "No operator attribution on DLQ mutations",
            "Auth user unused; no repaired_by column",
          ],
          [
            "Outbox lag has no age",
            "Count-only; arrival panel already has oldest-* pattern",
          ],
          [
            "Closed / flat accounts invisible in v_client_holding",
            "Inner join on holdings; UI reads only the view",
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
              <Text>Terminal staging → durable DLQ + ops reset to ACCEPTED</Text>
              <Text>Poison/transient/unknown taxonomy with attempt budgets</Text>
              <Text>Coverage gates include hottest ops-console paths</Text>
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

      <H2>Path to 92+</H2>
      <Table
        headers={["Change", "Est."]}
        rows={[
          ["Testcontainers CI tier on schema, view, concurrent shared CUSIP", "+4"],
          ["ON CONFLICT / re-select for advisor + security upserts", "+3"],
          ["Split stager poison vs transient I/O; TX-wrap ops recovery", "+2"],
          ["STAGING_FILE_MISSING retry budget + requeue verb", "+1"],
          ["Actor columns on DLQ mutations; outbox oldest-age", "+1"],
        ]}
      />

      <H3>Verdict</H3>
      <Text>
        Demo ship with confidence — recovery story for terminal staging is now demonstrable.
        Production still blocked on real-SQL CI (P1-3) and shared reference-entity races under
        burst (P1-1). Closing those two → ~95 with honest remaining P2s.
      </Text>
    </Stack>
  );
}
