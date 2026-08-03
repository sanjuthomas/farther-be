#!/usr/bin/env sh
# Retires the JDBC Source connector. Stager publishes ops.feed_file → topic portfolio
# via a claimed outbox (published_at + SKIP LOCKED). Keeping Connect around is optional
# for local tooling; this init job only ensures the old connector is gone.
set -eu

CONNECT_URL="${CONNECT_URL:-http://kafka-connect:8083}"
CONNECTOR_NAME="feed-file-connector"

echo "Waiting for Kafka Connect at ${CONNECT_URL} ..."
i=0
until curl -sf "${CONNECT_URL}/connectors" >/dev/null; do
  i=$((i + 1))
  if [ "$i" -gt 90 ]; then
    echo "Timed out waiting for Kafka Connect" >&2
    exit 1
  fi
  sleep 2
done

if curl -sf "${CONNECT_URL}/connectors/${CONNECTOR_NAME}" >/dev/null; then
  echo "Deleting retired connector ${CONNECTOR_NAME} (stager outbox is the publisher) ..."
  curl -sf -X DELETE "${CONNECT_URL}/connectors/${CONNECTOR_NAME}" >/dev/null
  sleep 1
  echo "Deleted."
else
  echo "Connector ${CONNECTOR_NAME} not present (ok — stager outbox publishes)."
fi

echo "Done."
