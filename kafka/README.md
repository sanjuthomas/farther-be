# Kafka

Apache Kafka **3.8 (KRaft)**. Topic `portfolio` carries feed-file **coordinates** produced by the **stager claimed outbox** (not JDBC Connect).

| Piece | Role | Host |
|---|---|---|
| `kafka` | Event bus (no ZooKeeper) | `localhost:9092` |
| `kafka-init` | Creates topic `portfolio` (4 partitions) | one-shot |
| `kafka-connect` | Optional Connect worker (JDBC source **retired**) | `http://localhost:8084` |
| `kafka-connect-init` | Deletes legacy `feed-file-connector` if present | one-shot |

## Topic `portfolio`

- Ensured at startup by [`create-portfolio-topic.sh`](create-portfolio-topic.sh)
- **4 partitions** (matches scaled ETL consumers)
- Message key: `client_id` (same client → same partition)
- Payload: feed-file coordinates from `ops.feed_file` (not the JSON body)
- Publisher: stager `FeedFilePublisher` — `SELECT … WHERE published_at IS NULL FOR UPDATE SKIP LOCKED`, produce, set `published_at`

```bash
# Peek topic
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
    --bootstrap-server localhost:9092 \
    --topic portfolio \
    --from-beginning --max-messages 5
```

Legacy JDBC connector config is kept under [`connectors/feed-file.json`](connectors/feed-file.json) for reference only; [`register-feed-file-connector.sh`](register-feed-file-connector.sh) deletes it and does not recreate it.
