-- farther-be OpenSLO catalog seed (Postgres initdb — first slo-catalog volume create only).
-- metricSourceRef "prometheus" must match OBSERVABILITY_MESH_SLO_PROVISIONER_DATASOURCE_NAMES.
-- SLI: assumptions.md — feeds ≤1k clients, E2E <30s for 99% over rolling 30 days.
-- Occasions = per-client feed_file becoming queryable after webhook accept.

INSERT INTO service_level_objectives (
  logical_key, version, stale, api_version, kind, name, content, created_by, created_at
) VALUES (
  'openslo/v1/SLI/farther-pipeline-e2e-30s',
  1, false, 'openslo/v1', 'SLI', 'farther-pipeline-e2e-30s',
  '{
    "apiVersion": "openslo/v1",
    "kind": "SLI",
    "metadata": {
      "name": "farther-pipeline-e2e-30s",
      "displayName": "Feed pipeline E2E under 30s"
    },
    "spec": {
      "description": "Ratio of client feed files available for query within 30s of webhook accept (ops.webhook_event.recorded_at → ETL processed).",
      "ratioMetric": {
        "good": {
          "metricSource": {
            "metricSourceRef": "prometheus",
            "spec": {
              "query": "sum(increase(farther_pipeline_e2e_seconds_bucket{le=\"30\"}[5m]))"
            }
          }
        },
        "total": {
          "metricSource": {
            "metricSourceRef": "prometheus",
            "spec": {
              "query": "sum(increase(farther_pipeline_e2e_seconds_count[5m]))"
            }
          }
        }
      }
    }
  }'::jsonb,
  'seed', TIMESTAMPTZ '2026-08-03T00:00:00Z'
) ON CONFLICT (logical_key, version) DO NOTHING;

INSERT INTO service_level_objectives (
  logical_key, version, stale, api_version, kind, name, content, created_by, created_at
) VALUES (
  'openslo/v1/SLO/farther-pipeline-e2e-30s-30d',
  1, false, 'openslo/v1', 'SLO', 'farther-pipeline-e2e-30s-30d',
  '{
    "apiVersion": "openslo/v1",
    "kind": "SLO",
    "metadata": {
      "name": "farther-pipeline-e2e-30s-30d",
      "displayName": "Feed pipeline E2E ≤30s (30-day rolling)"
    },
    "spec": {
      "service": "farther-feed-pipeline",
      "description": "For feeds of 1,000 clients or fewer: 99% of client files become queryable within 30 seconds of webhook accept, measured over a rolling 30-day window (assumptions.md technical Q3).",
      "indicatorRef": "farther-pipeline-e2e-30s",
      "timeWindow": [{ "duration": "30d", "isRolling": true }],
      "budgetingMethod": "Occurrences",
      "objectives": [{ "displayName": "E2E latency target", "target": 0.99 }]
    }
  }'::jsonb,
  'seed', TIMESTAMPTZ '2026-08-03T00:00:00Z'
) ON CONFLICT (logical_key, version) DO NOTHING;

-- Availability companion: terminal success (loaded | duplicate_payload) / all terminals.
-- Latency E2E is intentionally success-only so poison never pollutes the 30s SLI.

INSERT INTO service_level_objectives (
  logical_key, version, stale, api_version, kind, name, content, created_by, created_at
) VALUES (
  'openslo/v1/SLI/farther-pipeline-terminal-success',
  1, false, 'openslo/v1', 'SLI', 'farther-pipeline-terminal-success',
  '{
    "apiVersion": "openslo/v1",
    "kind": "SLI",
    "metadata": {
      "name": "farther-pipeline-terminal-success",
      "displayName": "Feed pipeline terminal success ratio"
    },
    "spec": {
      "description": "Ratio of terminal feed_file outcomes that are success (loaded or duplicate_payload) vs all terminals including poison and transient_exhausted.",
      "ratioMetric": {
        "good": {
          "metricSource": {
            "metricSourceRef": "prometheus",
            "spec": {
              "query": "sum(increase(farther_pipeline_terminal_total{outcome=~\"loaded|duplicate_payload\"}[5m]))"
            }
          }
        },
        "total": {
          "metricSource": {
            "metricSourceRef": "prometheus",
            "spec": {
              "query": "sum(increase(farther_pipeline_terminal_total[5m]))"
            }
          }
        }
      }
    }
  }'::jsonb,
  'seed', TIMESTAMPTZ '2026-08-03T00:00:00Z'
) ON CONFLICT (logical_key, version) DO NOTHING;

INSERT INTO service_level_objectives (
  logical_key, version, stale, api_version, kind, name, content, created_by, created_at
) VALUES (
  'openslo/v1/SLO/farther-pipeline-terminal-success-30d',
  1, false, 'openslo/v1', 'SLO', 'farther-pipeline-terminal-success-30d',
  '{
    "apiVersion": "openslo/v1",
    "kind": "SLO",
    "metadata": {
      "name": "farther-pipeline-terminal-success-30d",
      "displayName": "Feed pipeline availability (30-day rolling)"
    },
    "spec": {
      "service": "farther-feed-pipeline",
      "description": "99% of terminal ETL feed_file outcomes are success (loaded or duplicate_payload) over a rolling 30-day window. Complements the latency SLO, which intentionally excludes poison so failed work does not pollute p99.",
      "indicatorRef": "farther-pipeline-terminal-success",
      "timeWindow": [{ "duration": "30d", "isRolling": true }],
      "budgetingMethod": "Occurrences",
      "objectives": [{ "displayName": "Terminal success target", "target": 0.99 }]
    }
  }'::jsonb,
  'seed', TIMESTAMPTZ '2026-08-03T00:00:00Z'
) ON CONFLICT (logical_key, version) DO NOTHING;
