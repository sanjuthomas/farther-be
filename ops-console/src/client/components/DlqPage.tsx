import { useCallback, useEffect, useMemo, useState } from "react";
import type { DlqDetailSnapshot, DlqEntry, DlqListSnapshot, DlqStatus } from "../../shared/types";
import {
  fetchDlqDetail,
  fetchDlqList,
  requeueDlqOutbox,
  resubmitDlqs,
  retryDlqStaging,
  saveDlqPayload,
} from "../api";
import type { PublicConfig, Tokens } from "../auth";
import { ensureFreshTokens } from "../auth";
import { shortPath } from "../format";
import { Stat } from "./Stat";

function StatusPill({
  status,
  relatedDlqId,
  onOpenRelated,
}: {
  status: DlqStatus;
  relatedDlqId?: number | null;
  onOpenRelated?: (dlqId: number) => void;
}) {
  if (status === "ERRORED" && relatedDlqId != null) {
    return (
      <span className={`pill dlq-status ${status}`}>
        ERRORED (
        {onOpenRelated ? (
          <button
            type="button"
            className="dlq-related-link"
            onClick={() => onOpenRelated(relatedDlqId)}
          >
            {relatedDlqId}
          </button>
        ) : (
          relatedDlqId
        )}
        )
      </span>
    );
  }
  return <span className={`pill dlq-status ${status}`}>{status}</span>;
}

/** Default: REPAIRED first, then RESUBMITTED / ERRORED / NEW / PROCESSED. */
const STATUS_RANK: Record<DlqStatus, number> = {
  REPAIRED: 0,
  RESUBMITTED: 1,
  ERRORED: 2,
  NEW: 3,
  PROCESSED: 4,
};

type SortKey = "dlqId" | "status" | "since";
type SortDir = "asc" | "desc";

type SortState = { key: SortKey; dir: SortDir };

const DEFAULT_SORT: SortState = { key: "status", dir: "asc" };

function compareEntries(a: DlqEntry, b: DlqEntry, sort: SortState): number {
  let cmp = 0;
  if (sort.key === "dlqId") {
    cmp = a.dlqId - b.dlqId;
  } else if (sort.key === "status") {
    cmp = STATUS_RANK[a.status] - STATUS_RANK[b.status];
    if (cmp === 0) {
      cmp = new Date(b.inAt).getTime() - new Date(a.inAt).getTime();
    }
  } else {
    cmp = new Date(a.inAt).getTime() - new Date(b.inAt).getTime();
  }
  if (cmp === 0) {
    cmp = a.dlqId - b.dlqId;
  }
  return sort.dir === "asc" ? cmp : -cmp;
}

function SortableTh({
  label,
  column,
  sort,
  onSort,
}: {
  label: string;
  column: SortKey;
  sort: SortState;
  onSort: (key: SortKey) => void;
}) {
  const active = sort.key === column;
  const ariaSort = active ? (sort.dir === "asc" ? "ascending" : "descending") : "none";
  return (
    <th aria-sort={ariaSort}>
      <button
        type="button"
        className={`sort-th${active ? " active" : ""}`}
        onClick={() => onSort(column)}
      >
        {label}
        <span className="sort-indicator" aria-hidden="true">
          {active ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}
        </span>
      </button>
    </th>
  );
}

type Props = {
  config: PublicConfig;
  tokens: Tokens | null;
  onOpenEntry: (dlqId: number) => void;
};

function prettyPayload(raw: string | null): string {
  if (!raw) return "";
  try {
    return `${JSON.stringify(JSON.parse(raw), null, 2)}\n`;
  } catch {
    return raw;
  }
}

export function DlqListPage({ config, tokens, onOpenEntry }: Props) {
  const [snap, setSnap] = useState<DlqListSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<SortState>(DEFAULT_SORT);
  const [selected, setSelected] = useState<Set<number>>(() => new Set());
  const [resubmitting, setResubmitting] = useState(false);
  const [resubmitMsg, setResubmitMsg] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const data = await fetchDlqList(active, config.authDisabled);
      setSnap(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [config, tokens]);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(id);
  }, [refresh]);

  // Drop selections that are no longer live REPAIRED (status change, gone from list).
  useEffect(() => {
    const liveRepaired = new Set(
      (snap?.entries ?? []).filter((e) => e.status === "REPAIRED").map((e) => e.dlqId),
    );
    setSelected((prev) => {
      let changed = false;
      const next = new Set<number>();
      for (const id of prev) {
        if (liveRepaired.has(id)) {
          next.add(id);
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [snap]);

  const onSort = useCallback((key: SortKey) => {
    setSort((prev) =>
      prev.key === key ? { key, dir: prev.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" },
    );
  }, []);

  const entries = useMemo(() => {
    if (!snap) return [];
    return [...snap.entries].sort((a, b) => compareEntries(a, b, sort));
  }, [snap, sort]);

  const repairedIds = useMemo(
    () => entries.filter((e) => e.status === "REPAIRED").map((e) => e.dlqId),
    [entries],
  );

  const allRepairedSelected = repairedIds.length > 0 && repairedIds.every((id) => selected.has(id));
  const someRepairedSelected = repairedIds.some((id) => selected.has(id));

  const toggleOne = useCallback((dlqId: number, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) {
        next.add(dlqId);
      } else {
        next.delete(dlqId);
      }
      return next;
    });
  }, []);

  const toggleAllRepaired = useCallback(
    (checked: boolean) => {
      setSelected((prev) => {
        const next = new Set(prev);
        for (const id of repairedIds) {
          if (checked) {
            next.add(id);
          } else {
            next.delete(id);
          }
        }
        return next;
      });
    },
    [repairedIds],
  );

  const onResubmit = useCallback(async () => {
    if (selected.size === 0) return;
    setResubmitting(true);
    setResubmitMsg(null);
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const result = await resubmitDlqs(active, config.authDisabled, [...selected]);
      setSelected(new Set());
      setResubmitMsg(
        `Resubmitted ${result.entries.length} case(s) as ${result.zipFileName} (event ${result.eventId})`,
      );
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setResubmitting(false);
    }
  }, [selected, tokens, config, refresh]);

  const topCodes = snap
    ? Object.entries(snap.byErrorCode)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 4)
    : [];

  return (
    <section className="panel dlq-page">
      <div className="dlq-page-head">
        <div>
          <h2>Dead-letter queue</h2>
          <p className="hint">
            Repair poison payloads, select REPAIRED rows, then Resubmit (lands a zip + webhook). A
            monitor marks RESUBMITTED → PROCESSED or ERRORED (with the new DLQ id). Click DLQ,
            Status, or Since to sort.
          </p>
        </div>
        <button type="button" className="ghost" onClick={() => void refresh()}>
          Refresh
        </button>
      </div>

      {error && <p className="error">{error}</p>}
      {resubmitMsg && <p className="ok-msg">{resubmitMsg}</p>}

      {snap && (
        <>
          <div className="stats">
            <Stat label="Live cases" value={snap.total} tone={snap.total > 0 ? "bad" : "ok"} />
            <Stat
              label="NEW"
              value={snap.byStatus.NEW}
              tone={snap.byStatus.NEW > 0 ? "bad" : "ok"}
            />
            <Stat
              label="REPAIRED"
              value={snap.byStatus.REPAIRED}
              tone={snap.byStatus.REPAIRED > 0 ? "warn" : undefined}
            />
            <Stat label="RESUBMITTED" value={snap.byStatus.RESUBMITTED} />
            <Stat
              label="ERRORED"
              value={snap.byStatus.ERRORED}
              tone={snap.byStatus.ERRORED > 0 ? "bad" : undefined}
            />
            <Stat label="Last 1h" value={snap.last1h} />
            {topCodes.map(([code, count]) => (
              <Stat key={code} label={code} value={count} tone="warn" />
            ))}
          </div>

          {repairedIds.length > 0 && (
            <div className="dlq-selection-bar">
              <span className="meta">
                {selected.size === 0
                  ? `${repairedIds.length} repaired available`
                  : `${selected.size} repaired selected`}
              </span>
              {selected.size > 0 && (
                <>
                  <button type="button" onClick={() => void onResubmit()} disabled={resubmitting}>
                    {resubmitting ? "Resubmitting…" : "Resubmit selected"}
                  </button>
                  <button type="button" className="ghost" onClick={() => setSelected(new Set())}>
                    Clear selection
                  </button>
                </>
              )}
            </div>
          )}

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th className="dlq-check-col">
                    <input
                      type="checkbox"
                      aria-label="Select all repaired"
                      checked={allRepairedSelected}
                      ref={(el) => {
                        if (el) {
                          el.indeterminate = someRepairedSelected && !allRepairedSelected;
                        }
                      }}
                      disabled={repairedIds.length === 0}
                      onChange={(e) => toggleAllRepaired(e.target.checked)}
                    />
                  </th>
                  <SortableTh label="DLQ" column="dlqId" sort={sort} onSort={onSort} />
                  <SortableTh label="Status" column="status" sort={sort} onSort={onSort} />
                  <th>Ver</th>
                  <th>Client</th>
                  <th>Error</th>
                  <th>File</th>
                  <SortableTh label="Since" column="since" sort={sort} onSort={onSort} />
                  <th>Actor</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {entries.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="meta">
                      No live DLQ entries.
                    </td>
                  </tr>
                ) : (
                  entries.map((row) => {
                    const selectable = row.status === "REPAIRED";
                    return (
                      <tr key={row.dlqId} className={selectable ? "dlq-row-repaired" : undefined}>
                        <td className="dlq-check-col">
                          {selectable ? (
                            <input
                              type="checkbox"
                              aria-label={`Select DLQ ${row.dlqId}`}
                              checked={selected.has(row.dlqId)}
                              onChange={(e) => toggleOne(row.dlqId, e.target.checked)}
                            />
                          ) : (
                            <span className="dlq-check-placeholder" aria-hidden="true" />
                          )}
                        </td>
                        <td className="mono">{row.dlqId}</td>
                        <td>
                          <StatusPill
                            status={row.status}
                            relatedDlqId={row.relatedDlqId}
                            onOpenRelated={onOpenEntry}
                          />
                        </td>
                        <td className="mono">v{row.versionNumber}</td>
                        <td className="mono">{row.clientId ?? "—"}</td>
                        <td>
                          <span className="pill bad">{row.errorCode}</span>
                        </td>
                        <td className="mono" title={row.absolutePath ?? undefined}>
                          {row.fileName ?? shortPath(row.absolutePath ?? "")}
                        </td>
                        <td>{new Date(row.inAt).toLocaleString()}</td>
                        <td className="mono">{row.mutatedBy ?? "—"}</td>
                        <td>
                          <button
                            type="button"
                            className="ghost"
                            onClick={() => onOpenEntry(row.dlqId)}
                          >
                            Open
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

type DetailProps = {
  config: PublicConfig;
  tokens: Tokens | null;
  dlqId: number;
  onBack: () => void;
  onOpenEntry: (dlqId: number) => void;
};

export function DlqDetailPage({ config, tokens, dlqId, onBack, onOpenEntry }: DetailProps) {
  const [detail, setDetail] = useState<DlqDetailSnapshot | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [requeuing, setRequeuing] = useState(false);
  const [retryingStaging, setRetryingStaging] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const data = await fetchDlqDetail(active, config.authDisabled, dlqId);
      setDetail(data);
      setDraft(prettyPayload(data.entry.payload));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [config, tokens, dlqId]);

  useEffect(() => {
    void load();
  }, [load]);

  const onSave = async () => {
    setSaving(true);
    setSavedMsg(null);
    try {
      // Local JSON check before round-trip.
      JSON.parse(draft);
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const data = await saveDlqPayload(active, config.authDisabled, dlqId, draft);
      setDetail(data);
      setDraft(prettyPayload(data.entry.payload));
      setSavedMsg(`Saved as version ${data.entry.versionNumber} (${data.entry.status})`);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const entry: DlqEntry | undefined = detail?.entry;

  const canRequeue =
    !!entry &&
    entry.errorCode === "TRANSIENT_EXHAUSTED" &&
    (entry.status === "NEW" || entry.status === "ERRORED");

  const canRetryStaging =
    !!entry &&
    entry.errorCode === "STAGING_FAILED" &&
    (entry.status === "NEW" || entry.status === "ERRORED");

  const busy = saving || requeuing || retryingStaging;

  const onRequeue = async () => {
    setRequeuing(true);
    setSavedMsg(null);
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const data = await requeueDlqOutbox(active, config.authDisabled, dlqId);
      setDetail({ entry: data.entry, versions: data.versions });
      setDraft(prettyPayload(data.entry.payload));
      setSavedMsg(
        `Requeued feed_file id=${data.feedFileId}; DLQ marked ${data.entry.status}. ETL will claim again.`,
      );
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setRequeuing(false);
    }
  };

  const onRetryStaging = async () => {
    setRetryingStaging(true);
    setSavedMsg(null);
    try {
      let active = tokens;
      if (!config.authDisabled) {
        active = await ensureFreshTokens(config);
      }
      const data = await retryDlqStaging(active, config.authDisabled, dlqId);
      setDetail({ entry: data.entry, versions: data.versions });
      setDraft(prettyPayload(data.entry.payload));
      setSavedMsg(
        `Reset webhook_event id=${data.webhookEventId} to ACCEPTED; DLQ marked ${data.entry.status}. Stager will claim again.`,
      );
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setRetryingStaging(false);
    }
  };

  return (
    <section className="panel dlq-page">
      <div className="dlq-page-head">
        <div>
          <button type="button" className="ghost" onClick={onBack}>
            ← Back to DLQ list
          </button>
          <h2 style={{ marginTop: "0.75rem" }}>DLQ #{dlqId}</h2>
          {entry && (
            <p className="meta">
              <StatusPill
                status={entry.status}
                relatedDlqId={entry.relatedDlqId}
                onOpenRelated={onOpenEntry}
              />{" "}
              · {entry.errorCode} · live v{entry.versionNumber} · {entry.clientId ?? "no client_id"}{" "}
              · {entry.fileName ?? "—"}
              {entry.mutatedBy ? ` · by ${entry.mutatedBy}` : ""}
            </p>
          )}
        </div>
        <div className="actions">
          <button type="button" className="ghost" onClick={() => void load()} disabled={busy}>
            Reload
          </button>
          {canRequeue && (
            <button type="button" onClick={() => void onRequeue()} disabled={busy}>
              {requeuing ? "Requeuing…" : "Requeue outbox"}
            </button>
          )}
          {canRetryStaging && (
            <button type="button" onClick={() => void onRetryStaging()} disabled={busy}>
              {retryingStaging ? "Retrying…" : "Retry staging"}
            </button>
          )}
          <button
            type="button"
            onClick={() => void onSave()}
            disabled={
              busy ||
              !entry ||
              entry.errorCode === "TRANSIENT_EXHAUSTED" ||
              entry.errorCode === "STAGING_FAILED"
            }
          >
            {saving ? "Saving…" : "Save repaired"}
          </button>
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {savedMsg && <p className="ok-msg">{savedMsg}</p>}

      {entry && (
        <>
          <p className="hint detail-block">{entry.detail}</p>
          {entry.errorCode === "TRANSIENT_EXHAUSTED" &&
            (entry.status === "NEW" || entry.status === "ERRORED") && (
              <p className="hint">
                Transient ETL failures exhausted the attempt budget. Use{" "}
                <strong>Requeue outbox</strong> to clear <span className="mono">processed_at</span>{" "}
                / attempt_count so ETL can claim the same staging file again (no new zip).
              </p>
            )}
          {entry.errorCode === "STAGING_FAILED" &&
            (entry.status === "NEW" || entry.status === "ERRORED") && (
              <p className="hint">
                Stager unzip/checksum failed after the attempt budget. Use{" "}
                <strong>Retry staging</strong> to reset the webhook to{" "}
                <span className="mono">ACCEPTED</span> (clears attempt_count / failed_at) so stager
                can claim the same landing zip again — or ask the vendor for a new file.
              </p>
            )}

          <div className="dlq-meta-grid">
            <div>
              <span className="meta">Absolute path</span>
              <p className="mono wrap">{entry.absolutePath ?? "—"}</p>
            </div>
            <div>
              <span className="meta">Event</span>
              <p className="mono">{entry.eventId ?? "—"}</p>
            </div>
          </div>

          <h3 className="subhead">Payload</h3>
          {entry.errorCode === "STAGING_FAILED" ? (
            <p className="hint">
              No client JSON — staging never produced a feed file. Fix the landing zip (or infra),
              then <strong>Retry staging</strong>.
            </p>
          ) : (
            <p className="hint">
              Edit the client JSON and save. This closes the live version and inserts version{" "}
              {entry.versionNumber + 1} with status REPAIRED. Resubmit from the list when ready.
            </p>
          )}
          <textarea
            className="dlq-editor"
            spellCheck={false}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={entry.errorCode === "STAGING_FAILED"}
            rows={24}
          />

          <h3 className="subhead">Version history</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Ver</th>
                  <th>Status</th>
                  <th>In</th>
                  <th>Out</th>
                  <th>Error</th>
                  <th>Actor</th>
                  <th>Row</th>
                </tr>
              </thead>
              <tbody>
                {(detail?.versions ?? []).map((v) => (
                  <tr key={v.versionNumber}>
                    <td className="mono">v{v.versionNumber}</td>
                    <td>
                      <StatusPill
                        status={v.status}
                        relatedDlqId={v.relatedDlqId}
                        onOpenRelated={onOpenEntry}
                      />
                    </td>
                    <td>{new Date(v.inAt).toLocaleString()}</td>
                    <td className="mono">
                      {v.live ? "CURRENT" : new Date(v.outAt).toLocaleString()}
                    </td>
                    <td className="mono">{v.errorCode}</td>
                    <td className="mono">{v.mutatedBy ?? "—"}</td>
                    <td>{v.live ? <span className="pill ok">live</span> : "closed"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
