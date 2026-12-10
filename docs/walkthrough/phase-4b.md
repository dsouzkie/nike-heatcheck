# Phase 4b Walkthrough — Integrations, Resilience, Messaging & Postgres Query Plan

## 1. What Was Built

Phase 4b wired `core-api`'s hexagonal ports to real infrastructure adapters and verified every integration path against live containers via **Testcontainers** (`postgres:16-alpine`, `redis:7-alpine`, `redpanda:v24.2.11`) and **WireMock**:

1. **Resilience4j `ml-service` Client (`HttpMlServiceAdapter`, ADR-0020):**
   - Configured explicit connect/read timeouts on `RestClient`, exponential random backoff (**jittered retry**) on transient I/O and 5xx errors (ignoring 4xx), and a `COUNT_BASED` **CircuitBreaker**.
   - Designed to degrade gracefully:
     - `GET /v1/families/{id}/explanation` catches `MlServiceUnavailableException` and returns the last persisted weekly score marked `stale = true`.
     - `POST /v1/simulations` returns HTTP `503 Service Unavailable` as RFC 9457 `application/problem+json` because live counterfactuals cannot be served from stale scores.
   - `HttpMlServiceAdapterWireMockTest` asserts timeout handling, 3-attempt jittered retry recovery, full circuit breaker transitions (`CLOSED -> OPEN -> HALF_OPEN -> CLOSED`), and `stale = true` fallback without calling WireMock while `OPEN`.

2. **Idempotent Kafka Consumer (`FlagRaisedConsumer` + `KafkaConfig`, ADR-0017, ADR-0020):**
   - Consumes `heatcheck.flags.v1` using `@JsonIgnoreProperties(ignoreUnknown = true)` so additive minor schema fields never break ingestion.
   - Routes poison pills (malformed JSON / missing required fields) and unknown major `schema_version` (e.g., `2.0`) directly to `heatcheck.flags.v1.dlt` via `NonRetryableFlagEventException` without retrying.
   - Retries with exponential backoff (`MissingParentScoreException`) when a `FlagRaised` event arrives before its parent `(family_id, week_start, model_version)` row is imported into `weekly_scores`.
   - Deduplicates idempotently and **never resets** an `ACKNOWLEDGED`, `DISMISSED`, or `RESOLVED` flag back to `NEW` on redelivery or model rerun.
   - `FlagConsumerRedpandaIntegrationTest` consumes the committed real Phase 3 `flag_raised_v1.json` fixture end to end against Redpanda + Postgres 16 + Redis 7.

3. **Redis Watchlist Cache & Sliding-Window Limiter (`RedisWatchlistCacheAdapter`, ADR-0020):**
   - Caches hot `GET /v1/families` watchlist pages under O(1) epoch-versioned keys (`heatcheck:watchlist:v{epoch}:...`) with explicit TTL (`300s`).
   - `POST /v1/admin/scoring-runs/{week}/complete` and `PATCH /v1/flags/{id}` bump the epoch key atomically without `KEYS`/`SCAN` sweeps.
   - `RedisIntegrationTest` verifies cache miss → hit → invalidation and proves `RedisSlidingWindowRateLimiter` allows **exact capacity (10 of 40)** under 8-thread concurrency against real Redis 7.

4. **PostgreSQL 16 Partitioning, Flyway, Backfill & `EXPLAIN ANALYZE` (`PostgresFlywayAndExplainIntegrationTest`):**
   - Verified Flyway `V1__initial_schema.sql` against real Postgres 16.
   - Verified inserting an unlisted week (`2025-01-06`) into `weekly_scores_default`, reproduced the **default-partition trap** (attaching `weekly_scores_2025` fails while `weekly_scores_default` holds matching rows), and verified the 4-step split procedure from ADR-0018.
   - Verified duplicate import idempotency and the ADR-0017 reconciliation query (`GET /v1/admin/scoring-runs/{week}/reconciliation`).
   - Backfilled 6 real H&M scoring weeks (`2020-04-20` through `2020-05-25`, `22,503` scored family-week rows in `weekly_scores_2020`; spent holdout untouched) during the **local real-data run** (CI uses a 21,000-row synthetic fallback because `data/scores/` is gitignored) and captured `EXPLAIN (ANALYZE, BUFFERS)` with and without `idx_weekly_scores_watchlist` (recorded in `docs/design-doc.md`):
     - **With `idx_weekly_scores_watchlist`:** `Index Only Scan` on `weekly_scores_2020_week_start_model_version_rank_family_id__idx`, **0 sort**, `weekly_scores_2020` `Buffers: shared hit=6` (total `shared hit=157`), **Execution Time `0.276 ms`** (Planning `2.117 ms`).
     - **Without `idx_weekly_scores_watchlist`:** `Seq Scan` on `weekly_scores_2020` (`19,669` rows filtered out) + `Hash Join` + `top-N heapsort`, `weekly_scores_2020` `Buffers: shared hit=256` (total `shared hit=307`), **Execution Time `3.776 ms`** (Planning `1.894 ms`).
     - **Caveats:** Partitions are **yearly** (`weekly_scores_2020`), so no weekly partition-pruning benefit is claimed within 2020; scored weeks `<= 2020-04-20` (specifically `2020-04-20`) are **in-sample** for `lgbm-oof-sigmoid-v2` (`train_end = 2020-04-20`).

5. **OpenAPI Contract & CI:**
   - Published `core-api/openapi.json` from the live Spring Boot `/v3/api-docs` endpoint.
   - Updated `.github/workflows/ci.yml` so the `java` job verifies Docker availability and runs unit + Testcontainers integration tests, ArchUnit, Spotless, and the JaCoCo `>= 80%` gate on `:domain` and `:application`.

---

## 2. Interview Talking Points from Phase 4b

- **"What happens if a Kafka `FlagRaised` event arrives before the bulk `scores.ndjson` HTTP import finishes?"**
  - The consumer checks `weeklyScoreExists(family_id, week_start, model_version)` and throws a retryable `MissingParentScoreException`. Spring Kafka's `DefaultErrorHandler` retries with exponential backoff until the parent row lands (proven in `FlagConsumerRedpandaIntegrationTest`), routing to `heatcheck.flags.v1.dlt` only if retries are exhausted.
- **"How do you prevent a redelivered Kafka event from wiping out a planner's `ACKNOWLEDGED` or `DISMISSED` disposition?"**
  - `flags` has a unique constraint on `(family_id, week_start, model_version)` and uses `ON CONFLICT DO NOTHING` on consumer inserts; for reruns with a new `model_version`, we query any prior non-`NEW` disposition on `(family_id, week_start)` and carry it forward.
- **"Why use epoch-versioned keys in Redis instead of `KEYS heatcheck:watchlist:*` + `DEL`?"**
  - `KEYS` blocks single-threaded Redis and `SCAN` is O(N) with race windows under concurrent reads. Incrementing a single `heatcheck:watchlist:epoch` counter is O(1), atomic, and old epoch keys expire naturally via TTL.
