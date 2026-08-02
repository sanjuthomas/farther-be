# Kafka & JDBC Source

Apache Kafka **3.8 (KRaft)** plus Confluent Kafka Connect with the JDBC Source connector.

| Piece | Role | Host |
|---|---|---|
| `kafka` | Event bus (no ZooKeeper) | `localhost:9092` |
| `kafka-init` | Creates topic `portfolio` (4 partitions) | one-shot |
| `kafka-connect` | JDBC Source worker | `http://localhost:8084` |
| `kafka-connect-init` | Registers `feed-file-connector` | one-shot |

No user interface — REST and CLI only.

## Topic `portfolio`

- Ensured at startup by [`create-portfolio-topic.sh`](create-portfolio-topic.sh)
- **4 partitions** (matches scaled ETL consumers)
- Message key: `client_id` (same client → same partition)
- Payload: feed-file coordinates from `ops.feed_file` (not the JSON body)

## JDBC connector

Config: [`connectors/feed-file.json`](connectors/feed-file.json)

| Setting | Value |
|---|---|
| Class | `io.confluent.connect.jdbc.JdbcSourceConnector` |
| Source DB | `farther_ops` |
| Mode | `incrementing` on `ops.feed_file.id` |
| Topic | `portfolio` (via `topic.prefix`) |
| Poll | `poll.interval.ms=1000`, `batch.max.rows=2000` |
| Key SMTs | `ValueToKey` + `ExtractField` on `client_id` |

```bash
# Connector status
curl -s http://localhost:8084/connectors/feed-file-connector/status | jq

# Peek topic
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 \
  --topic portfolio \
  --from-beginning --max-messages 5
```

Connect image build: [`connect/Dockerfile`](connect/Dockerfile).
