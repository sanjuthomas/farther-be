import type { OutboxSnapshot } from "../../shared/types";
import { toneForLag } from "../format";
import { Stat } from "./Stat";

type Props = { data: OutboxSnapshot };

export function OutboxPanel({ data }: Props) {
  const lagTone = toneForLag(data.outboxLag);

  return (
    <section className="panel">
      <h2>Outbox</h2>
      <div className="stats">
        <Stat label="Outbox lag" value={data.outboxLag} tone={lagTone} />
        <Stat label="Unprocessed" value={data.unprocessedCount} tone={lagTone} />
        <Stat label="Claimed" value={data.claimedCount} />
        <Stat label="feed_file rows" value={data.feedFileTotal} />
        <Stat label="Max feed_file id" value={data.maxFeedFileId} />
      </div>
      <p className="meta">
        Outbox lag = unprocessed <span className="mono">ops.feed_file</span> rows (
        <span className="mono">processed_at IS NULL</span>). ETL replicas claim them with{" "}
        <span className="mono">SKIP LOCKED</span>, load portfolio (or DLQ), then set{" "}
        <span className="mono">processed_at</span>.
      </p>
    </section>
  );
}
