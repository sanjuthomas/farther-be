import type { OutboxSnapshot } from "../../shared/types";
import { toneForLag } from "../format";
import { Stat } from "./Stat";

type Props = { data: OutboxSnapshot };

function shortChecksum(checksum: string | null): string {
  if (!checksum) return "—";
  return checksum.length <= 12 ? checksum : `${checksum.slice(0, 12)}…`;
}

export function OutboxPanel({ data }: Props) {
  const lagTone = toneForLag(data.outboxLag);
  const skipTone = data.duplicatePayloadLast24h > 0 ? "warn" : "ok";

  return (
    <section className="panel">
      <h2>Outbox</h2>
      <div className="stats">
        <Stat label="Outbox lag" value={data.outboxLag} tone={lagTone} />
        <Stat label="Unprocessed" value={data.unprocessedCount} tone={lagTone} />
        <Stat label="Claimed" value={data.claimedCount} />
        <Stat label="feed_file rows" value={data.feedFileTotal} />
        <Stat label="Max feed_file id" value={data.maxFeedFileId} />
        <Stat
          label="Checksum skips (24h)"
          value={data.duplicatePayloadLast24h}
          tone={skipTone}
        />
      </div>
      <p className="meta">
        Outbox lag = unprocessed <span className="mono">ops.feed_file</span> rows (
        <span className="mono">processed_at IS NULL</span>). ETL replicas claim them with{" "}
        <span className="mono">SKIP LOCKED</span>, load portfolio (or DLQ / checksum skip), then set{" "}
        <span className="mono">processed_at</span> and{" "}
        <span className="mono">terminal_outcome</span>.
      </p>
      {data.recentDuplicatePayload.length > 0 ? (
        <>
          <h3>Recent checksum skips</h3>
          <p className="meta">
            Identical client JSON SHA-256 already applied — outbox marked processed, portfolio not
            rewritten.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>id</th>
                  <th>client</th>
                  <th>file</th>
                  <th>checksum</th>
                  <th>processed</th>
                </tr>
              </thead>
              <tbody>
                {data.recentDuplicatePayload.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.id}</td>
                    <td className="mono">{row.clientId}</td>
                    <td className="mono">{row.fileName}</td>
                    <td className="mono" title={row.payloadChecksum ?? undefined}>
                      {shortChecksum(row.payloadChecksum)}
                    </td>
                    <td className="mono">{row.processedAt}</td>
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
