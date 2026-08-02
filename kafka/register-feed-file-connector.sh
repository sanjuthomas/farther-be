#!/usr/bin/env sh
# Registers the JDBC Source connector for ops.feed_file → topic portfolio.
# Deletes and recreates if the connector already exists so config updates apply.
set -eu

CONNECT_URL="${CONNECT_URL:-http://kafka-connect:8083}"
CONNECTOR_FILE="${CONNECTOR_FILE:-/connectors/feed-file.json}"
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
  echo "Deleting existing connector ${CONNECTOR_NAME} ..."
  curl -sf -X DELETE "${CONNECT_URL}/connectors/${CONNECTOR_NAME}" >/dev/null
  sleep 2
fi

echo "Creating connector ${CONNECTOR_NAME} ..."
curl -sf -X POST \
  -H "Content-Type: application/json" \
  --data @"${CONNECTOR_FILE}" \
  "${CONNECT_URL}/connectors"
echo

echo "Connector status:"
curl -s "${CONNECT_URL}/connectors/${CONNECTOR_NAME}/status" || true
echo
echo "Done."
