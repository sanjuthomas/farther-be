import type { StagingSnapshot } from "../../shared/types";
import { Stat } from "./Stat";

type Props = { data: StagingSnapshot };

export function StagingPanel({ data }: Props) {
  return (
    <section className="panel">
      <h2>Staging</h2>
      <div className="stats">
        <Stat label="Feed files" value={data.feedFileTotal} />
        <Stat label="Distinct zips" value={data.distinctZips} />
        <Stat label="Files last 1h" value={data.feedFileLast1h} />
        <Stat label="Files last 24h" value={data.feedFileLast24h} />
        <Stat
          label="Active claims"
          value={data.processingClaims}
          tone={data.processingClaims > 0 ? "warn" : "ok"}
        />
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Id</th>
              <th>Client</th>
              <th>Zip / file</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            {data.recent.map((row) => (
              <tr key={row.id}>
                <td className="mono">{row.id}</td>
                <td className="mono">{row.clientId}</td>
                <td className="mono" title={row.absolutePath}>
                  {row.zipFileName}
                  <br />
                  {row.fileName}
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
