# ADR-0003: Redpanda (Kafka-Compatible Broker) and At-Least-Once Idempotent Delivery

Status: Accepted

## Context
Weekly scoring runs produce risk scores and `FlagRaised` events for product families. Decoupling the batch scoring job from `core-api` via an event stream demonstrates asynchronous event-driven ingestion, replayability, and backpressure handling. Running a full multi-container Kafka + ZooKeeper (or KRaft) cluster locally consumes significant memory.

## Decision
- Use **Redpanda** as the local Kafka-compatible broker in `docker-compose.yml` and Testcontainers, speaking the standard Kafka wire protocol.
- Publish `FlagRaised` events to topic `heatcheck.flags.v1` keyed by `family_id` (preserving per-family ordering).
- Implement **at-least-once delivery** with an **idempotent consumer** in `core-api` using a composite deduplication key `(family_id, week_start, model_version)`.
- Configure bounded retry with exponential backoff and a dead-letter topic (`heatcheck.flags.v1.dlt`) for poison pills.

## Alternatives Considered
- **Apache Kafka (KRaft):** Industry standard and wire-compatible; heavier local footprint for a single developer laptop. Because we use standard Kafka clients, switching to Apache Kafka or AWS MSK in production requires only configuration changes.
- **Direct HTTP POST from scoring job to `core-api`:** Simpler, but tightly couples batch scoring availability to `core-api` uptime and loses replayable event history.

## Consequences
- **Positive:** Lightweight single-binary local broker; standard Kafka client APIs (`spring-kafka`, `confluent-kafka`/`kafka-python`); clean operational story for retries, DLQ, and consumer lag monitoring.
- **Negative:** Redpanda is not identical to Apache Kafka operationally (e.g., JVM tuning differs), though client semantics match.
- **Follow-ups:** Document failure modes (broker down, consumer lag, duplicate delivery) in `docs/design-doc.md` and test idempotency in Phase 4.
