import type { ArrivalSnapshot } from "../../shared/types";
import { formatAge, shortPath } from "../format";
import { Stat } from "./Stat";

type Props = { data: ArrivalSnapshot };

export function ArrivalPanel({ data }: Props) {
  const queueTone =
    data.byStatus.ACCEPTED === 0
      ? "ok"
      : data.oldestAcceptedAgeSeconds !== null && data.oldestAcceptedAgeSeconds > 120
        ? "bad"
        : "warn";
  const processingTone =
    data.byStatus.PROCESSING === 0
      ? "ok"
      : data.oldestProcessingAgeSeconds !== null && data.oldestProcessingAgeSeconds > 300
        ? "bad"
        : "warn";
  const failedTone = data.byStatus.FAILED > 0 ? "bad" : "ok";

  return (
    <section className="panel">
      <h2>Arrival</h2>
      <div className="stats">
        <Stat label="Accepted queue" value={data.byStatus.ACCEPTED} tone={queueTone} />
        <Stat label="Processing" value={data.byStatus.PROCESSING} tone={processingTone} />
        <Stat label="Processed" value={data.byStatus.PROCESSED} />
        <Stat label="Failed zips" value={data.byStatus.FAILED} tone={failedTone} />
        <Stat label="Last 1h" value={data.last1h} />
        <Stat label="Oldest accepted" value={formatAge(data.oldestAcceptedAgeSeconds)} tone={queueTone} />
        <Stat
          label="Oldest processing"
          value={formatAge(data.oldestProcessingAgeSeconds)}
          tone={processingTone}
        />
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>Event</th>
              <th>Path</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            {data.recent.map((row) => (
              <tr key={row.id}>
                <td>
                  <span className={`pill ${row.status}`}>{row.status}</span>
                </td>
                <td className="mono">{row.eventId.slice(0, 8)}</td>
                <td className="mono" title={row.absolutePath}>
                  {shortPath(row.absolutePath)}
                </td>
                <td>{new Date(row.recordedAt).toLocaleTimeString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {data.failed.length > 0 ? (
        <>
          <h3 className="subhead">Failed zip files (terminal)</h3>
          <p className="hint">
            Unzip failed after max attempts. Vendor must send a new file — these are not retried.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Path</th>
                  <th>Attempts</th>
                  <th>Error</th>
                  <th>Failed</th>
                </tr>
              </thead>
              <tbody>
                {data.failed.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.eventId.slice(0, 8)}</td>
                    <td className="mono" title={row.absolutePath}>
                      {shortPath(row.absolutePath)}
                    </td>
                    <td>{row.attemptCount}</td>
                    <td title={row.lastError ?? undefined}>{row.lastError ?? "—"}</td>
                    <td>
                      {row.failedAt
                        ? new Date(row.failedAt).toLocaleTimeString()
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </section>
  );
}
