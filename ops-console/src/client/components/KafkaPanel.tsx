import type { KafkaSnapshot } from "../../shared/types";
import { toneForLag } from "../format";
import { Stat } from "./Stat";

type Props = { data: KafkaSnapshot };

export function KafkaPanel({ data }: Props) {
  const connectorOk = data.connectorState === "RUNNING" && data.taskState === "RUNNING";
  const publishTone = toneForLag(data.publishLag);

  return (
    <section className="panel">
      <h2>Kafka</h2>
      <div className="stats">
        <Stat
          label="Publish lag"
          value={data.publishLag}
          tone={publishTone}
        />
        <Stat
          label="Consumer lag"
          value={data.consumerLagTotal}
          tone={toneForLag(data.consumerLagTotal)}
        />
        <Stat label="Topic messages" value={data.topicMessages} />
        <Stat
          label="Connector"
          value={data.connectorState ?? "—"}
          tone={connectorOk ? "ok" : "bad"}
        />
        <Stat label="JDBC offset" value={data.jdbcIncrementingOffset ?? "—"} />
        <Stat label="Max feed_file id" value={data.maxFeedFileId} />
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Partition</th>
              <th>End offset</th>
            </tr>
          </thead>
          <tbody>
            {data.partitionEndOffsets.map((p) => (
              <tr key={p.partition}>
                <td>{p.partition}</td>
                <td className="mono">{p.endOffset}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.consumerGroups.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>Group</th>
                <th>Lag</th>
              </tr>
            </thead>
            <tbody>
              {data.consumerGroups.map((g) => (
                <tr key={g.groupId}>
                  <td className="mono">{g.groupId}</td>
                  <td>{g.lag}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <p className="meta">
        Publish lag ≈ unpublished feed_file rows (min of JDBC offset lag and feed_file − topic
        messages — Connect commits offsets after produce). Consumer lag appears when an ETL group
        commits on <span className="mono">{data.topic}</span>.
      </p>
    </section>
  );
}
