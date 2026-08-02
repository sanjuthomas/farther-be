FROM confluentinc/cp-kafka-connect:7.6.1

# JDBC Source is not bundled in cp-kafka-connect; install via Confluent Hub.
RUN confluent-hub install --no-prompt confluentinc/kafka-connect-jdbc:10.7.6
