#!/usr/bin/env sh
# Ensures the portfolio topic exists with 4 partitions.
set -eu

BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:29092}"
TOPIC="${KAFKA_TOPIC:-portfolio}"
PARTITIONS="${KAFKA_PARTITIONS:-4}"
REPLICATION="${KAFKA_REPLICATION_FACTOR:-1}"

echo "Waiting for Kafka at ${BOOTSTRAP} ..."
i=0
until /opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" --list >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -gt 60 ]; then
    echo "Timed out waiting for Kafka" >&2
    exit 1
  fi
  sleep 2
done

if /opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" --list | grep -qx "${TOPIC}"; then
  CURRENT="$(/opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" --describe --topic "${TOPIC}" \
    | sed -n 's/.*PartitionCount: \([0-9]*\).*/\1/p' | head -n1)"
  echo "Topic ${TOPIC} exists with ${CURRENT} partition(s)."
  if [ "${CURRENT}" -lt "${PARTITIONS}" ]; then
    echo "Increasing ${TOPIC} to ${PARTITIONS} partitions ..."
    /opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" \
      --alter --topic "${TOPIC}" --partitions "${PARTITIONS}"
  fi
else
  echo "Creating topic ${TOPIC} with ${PARTITIONS} partitions ..."
  /opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" \
    --create \
    --topic "${TOPIC}" \
    --partitions "${PARTITIONS}" \
    --replication-factor "${REPLICATION}"
fi

/opt/kafka/bin/kafka-topics.sh --bootstrap-server "${BOOTSTRAP}" --describe --topic "${TOPIC}"
echo "Done."
