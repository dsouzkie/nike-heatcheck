# ADR-0020: Resilience4j Client Policies, Kafka Consumer Retry/DLT, and Redis Watchlist Caching

Status: Accepted

## Context
`core-api` integrates with three external systems:
1. **`ml-service` (HTTP):** serves live `/explain` and `/whatif` calls. It may experience transient latency spikes, 5xx errors, or complete outages.
2. **Redpanda / Kafka (`heatcheck.flags.v1`):** delivers `FlagRaised` workflow events produced by the weekly scoring batch job. Events can arrive out of order (before the bulk `scores.ndjson` HTTP import completes), be redelivered (at-least-once semantics), contain unknown additive fields, or carry poison-pill / incompatible major `schema_version` payloads.
3. **Redis 7:** serves as a read-through cache for hot `GET /v1/families` watchlist queries and optionally backs the distributed sliding-window rate limiter.

## Decision
1. **Resilience4j on `HttpMlServiceAdapter` (designed to degrade gracefully):**
   - **Timeouts:** Explicit connect timeout (`2s`) and read timeout (`3s`, configurable via `heatcheck.ml-service.*`) on `SimpleClientHttpRequestFactory` backing Spring's `RestClient`.
   - **Jittered retries:** Resilience4j `Retry` with exponential random backoff (`IntervalFunction.ofExponentialRandomBackoff`, default 3 attempts, 100ms initial wait) on transient I/O / 5xx failures. Non-retryable 4xx errors (e.g. HTTP 422 out-of-bounds `/whatif`) are never retried.
   - **Circuit breaker:** Resilience4j `CircuitBreaker` (`COUNT_BASED` sliding window, configurable failure rate and wait-duration in open state) with observable state transitions (`CLOSED -> OPEN -> HALF_OPEN -> CLOSED`).
   - **Degraded behavior:**
     - `GET /v1/families/{id}/explanation`: on `ml-service` outage or open circuit, `HeatCheckApplicationService` falls back to persisted `weekly_scores` + stored `reasons` in Postgres and returns `stale = true`.
     - `POST /v1/simulations`: live counterfactuals cannot be served from stale data; on `ml-service` outage or open circuit, `core-api` returns HTTP `503 Service Unavailable` as RFC 9457 `application/problem+json`.
2. **Kafka consumer (`FlagRaisedConsumer`) delivery & error-handling semantics:**
   - **Schema evolution:** Unknown JSON properties are ignored (`@JsonIgnoreProperties(ignoreUnknown = true)`). `schema_version` is parsed as `<major>.<minor>`: major version `1` is accepted; any unknown major version (e.g. `2.0`) throws `NonRetryableFlagEventException` and is routed directly to `heatcheck.flags.v1.dlt` without retry.
   - **Poison pills:** Malformed JSON or missing required fields throw `NonRetryableFlagEventException` and route directly to `heatcheck.flags.v1.dlt`.
   - **Out-of-order parent retry:** If the parent `(family_id, week_start, model_version)` row does not yet exist in `weekly_scores`, the consumer throws `MissingParentScoreException` (retryable). Spring Kafka's `DefaultErrorHandler` retries with exponential backoff (`ExponentialBackOffWithMaxRetries`), and routes to `heatcheck.flags.v1.dlt` only if the parent still has not landed after max attempts.
   - **Idempotency & disposition preservation:** Deduplicated on `event_id` (UUIDv5) and `(family_id, week_start, model_version)`. Redelivering an event or rerunning with a new `model_version` **never resets** an `ACKNOWLEDGED`, `DISMISSED`, or `RESOLVED` flag back to `NEW`.
3. **Redis watchlist cache:**
   - `RedisWatchlistCacheAdapter` caches serialized `WatchlistPage` responses under a versioned namespace key (`heatcheck:watchlist:v{epoch}:{week}:{minRisk}:{page}:{size}`) with explicit TTL (default `300s`).
   - Calling `POST /v1/admin/scoring-runs/{week}/complete` or `PATCH /v1/flags/{id}` increments the Redis namespace epoch (`INCR heatcheck:watchlist:epoch`) so invalidation is `O(1)` without expensive `KEYS`/`SCAN` sweeps.

## Alternatives Considered
- **Spring Cloud OpenFeign + Hystrix:** Hystrix is deprecated; Spring 6 `RestClient` + Resilience4j programmatic decorators keep dependencies minimal and tests fast.
- **`SCAN`/`DEL` cache invalidation:** O(N) over keyspace and prone to race conditions under concurrent writes; epoch-bumped keys are atomic and O(1).

## Consequences
- **Positive:** Every degradation path is deterministic, testable with WireMock and Testcontainers, and avoids cascading failures.
- **Negative:** Stale keys from previous cache epochs remain in Redis until their 300s TTL expires (bounded memory overhead).
