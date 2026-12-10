# Phase 4a Walkthrough: Core API Foundation (Hexagonal Java 21 / Spring Boot 3)

This walkthrough covers **Phase 4a** of `core-api/`: ADRs 0017–0019, pure-Java `domain` and `application` modules, Flyway partitioned PostgreSQL schema, REST `/v1` endpoints with RFC 9457 `problem+json`, JWT RBAC, both `RateLimiter` implementations, `scores.ndjson` bulk import, ArchUnit, and JaCoCo `>= 80%`. (Phase 4b will add the Kafka consumer, Redis watchlist cache, Resilience4j circuit breaker + stale fallback, and Testcontainers + `EXPLAIN ANALYZE`.)

---

## 1. What Was Built

1. **ADRs 0017–0019**
   - [ADR-0017](../adr/0017-full-weekly-scores-ingestion-vs-flag-events.md): Single bulk path (`scores.ndjson` → `POST /v1/admin/scoring-runs/import`, zero Parquet in Java), workflow-semantics justification (scores = catalog data loads, `FlagRaised` = actionable planner workflow events), ordering + retry semantics, completion cache invalidation, reconciliation SQL query, and `model_version` rerun behavior.
   - [ADR-0018](../adr/0018-jdbc-template-vs-jpa.md): Spring `JdbcTemplate` / `NamedParameterJdbcTemplate` over JPA/Hibernate for explicit partitioned SQL, `ON CONFLICT` batch upserts, and zero ORM proxy overhead.
   - [ADR-0019](../adr/0019-rate-limiter-lld-and-jwt-rbac.md): `RateLimiter` interface with two implementations (`memory` token bucket, `redis` sliding-window Lua script), HS256 JWT RBAC (`PLANNER` / `ADMIN`), RFC 9457 `ProblemDetail`, and SHA-256 `Idempotency-Key` payload-mismatch `409 Conflict`.

2. **Hexagonal `domain` & `application` Modules (Pure Java 21, Zero Framework Deps)**
   - `domain/`: `ProductFamily`, `ProductFamilyId`, `WeeklyRiskScore`, `Flag` (state machine + `onRedelivery` preserving `ACKNOWLEDGED`/`DISMISSED`/`RESOLVED` so redeliveries never reset to `NEW`), `FlagStatus`, `Reason`, `Simulation`, `ModelVersion`, `Role`, and typed domain exceptions.
   - `application/`: `RateLimiter` port + `InMemoryTokenBucketRateLimiter` (clock-injectable, tested across 40 concurrent threads), `ScoreStorePort`, `MlServicePort`, `CacheInvalidationPort`, and `HeatCheckApplicationService` (including `Idempotency-Key` replay vs. `409` payload-mismatch conflict).
   - Enforced mechanically by **ArchUnit** (`DomainArchitectureTest`, `HexagonalArchitectureTest`) and **JaCoCo `>= 80%` line coverage** (`jacocoTestCoverageVerification` wired into `gradle check`). Note: `adapters` is intentionally outside the unit-test JaCoCo gate and is verified via Spring `@WebMvcTest`, contract tests, and Phase 4b Testcontainers integration tests.

3. **Flyway Partitioned Schema & REST `/v1` Adapters**
   - `V1__initial_schema.sql`: `families`, `model_versions`, `weekly_scores` (**range-partitioned by `week_start`** with `2018`, `2019`, `2020`, and **`weekly_scores_default`** so unlisted weeks always insert cleanly), `flags` (unique `event_id`), `reasons`, `simulations` (unique `idempotency_key` + `request_hash`), `audit_log`, and covering watchlist index `idx_weekly_scores_watchlist`.
   - `HeatCheckController`: `/v1/families` (`minRisk` on `calibrated_prob`, ordered by `rank ASC`), `/v1/families/{id}`, `/v1/families/{id}/explanation`, `/v1/simulations` (`Idempotency-Key` + `RateLimiter`), `/v1/flags/{id}`, `/v1/model/metrics`, `POST /v1/admin/scoring-runs/import` (`ADMIN`-only NDJSON import), and `POST /v1/admin/scoring-runs/{week}/complete`.
   - `RedisSlidingWindowRateLimiter` (atomic Lua ZSET script) + `JdbcScoreStoreAdapter` + `HttpMlServiceAdapter` + `GlobalExceptionHandler` (RFC 9457 `application/problem+json`).
   - `MlServiceOpenApiContractTest`: verifies `core-api`'s `ml-service` client DTO fields and paths match committed `ml-service/openapi.json`.
   - Committed real Phase 3 `FlagRaised` fixture in `core-api/adapters/src/test/resources/fixtures/flag_raised_v1.json` (ready for Phase 4b Kafka consumer tests).

---

## 2. Interview Talking Points from Phase 4a

- **"Walk through your `RateLimiter` LLD."**
  - Application code depends only on `RateLimiter.tryConsume(String key)` returning `RateLimitDecision(allowed, remaining, retryAfterSeconds)`. Configuration selects between `InMemoryTokenBucketRateLimiter` (injectable `Clock`, per-key synchronized refill) and `RedisSlidingWindowRateLimiter` (single atomic Lua script removing expired entries, checking `ZCARD`, and adding the timestamped member).
- **"Why `JdbcTemplate` instead of JPA for `weekly_scores`?"**
  - `weekly_scores` is range-partitioned by `week_start` with composite PK `(family_id, week_start, model_version)` and needs 4,000-row `ON CONFLICT DO UPDATE` batch upserts plus predictable covering-index scans (`EXPLAIN ANALYZE` verified in Phase 4b). `JdbcTemplate` maps straight to pure Java 21 domain records with zero ORM abstraction leaks.
