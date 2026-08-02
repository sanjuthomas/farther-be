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

  return (
    <section className="panel">
      <h2>Arrival</h2>
      <div className="stats">
        <Stat label="Accepted queue" value={data.byStatus.ACCEPTED} tone={queueTone} />
        <Stat label="Processing" value={data.byStatus.PROCESSING} tone={processingTone} />
        <Stat label="Processed" value={data.byStatus.PROCESSED} />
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
    </section>
  );
}
