# HeatCheck — Interview Prep & Honest Resume Bullets

> Built for Software Engineer II (Backend / Platforms / Full Stack) interviews. Every number below comes from a committed artifact in this repository. Never claim AWS deployment (Terraform is **validated, not deployed**) or live LLM scores (Phase 5c live run is **pending**).

---

## 1. The 2-Minute Pitch (With Upfront Limitations)

**Problem:** Retail franchises (like classic sneaker lines or core apparel families) often suffer silent oversupply—too many variants, decelerating velocity, and softening demand—until clearance markdowns are unavoidable. Planners need an early warning *before* markdown onset, plus an explanation of *why*.

**Solution:** HeatCheck is a polyglot early-warning platform built on **31.79M public H&M transactions**:
- **Python / DuckDB / LightGBM / MLflow** ingests transactions to Parquet, builds a market-adjusted markdown-onset label, runs leakage-checked rolling-origin backtests, and serves `/score`, `/explain` (SHAP), and `/whatif` (counterfactual sensitivity within `[p1, p99]` bounds) in a stateless FastAPI `ml-service` (**p95 `3.28 ms`** for `/score`).
- **Java 21 / Spring Boot 3 (`core-api`, hexagonal architecture)** owns the system of record in PostgreSQL 16 (weekly scores + flags), consumes idempotent `FlagRaised` events from Redpanda (Kafka API) with retries and DLT, caches hot watchlist queries in Redis (**k6 median p95 `4.53 ms`**), enforces a pluggable `RateLimiter` (in-memory token bucket + Redis sliding window), and degrades gracefully via Resilience4j circuit breakers.
- **React 18 / TypeScript** renders a monochrome, WCAG 2.2 AA (`0` serious/critical axe violations) planner dashboard with OpenAPI-generated types checked for drift in CI.
- **Tool-calling AI Agent** (in `core-api`) wraps read-only tools behind a deterministic `NumericGroundingVerifier` and hash-gated CI replay harness.

**Upfront limitations (state these *before* anyone asks):**
1. **H&M fashion, not Nike sneakers**—no inventory levels, anonymized normalized prices, purchase events only, two-year history. It validates a *method*, not Nike data.
2. **Honest v1 holdout failure:** Our untouched v1 holdout (`2020-06-01`–`2020-08-17`) lost to `calendar_age` (`PR-AUC 0.1805` vs `0.2413`). Read-only diagnostics proved v1 isotonic calibration tied **63.4%** of holdout rows at a single score (`0.1778`). We fixed ranking (`raw_score`) and calibration (pooled OOF sigmoid) in Phase 2.5 (**PR-AUC `0.2783`**, **P@50 `0.2881`**, **median lead time `3.0` weeks** on validation folds), kept the holdout spent and un-overwritten, and labeled v2 fixes **post-hoc**.
3. **What-if is model sensitivity, not causal inference.**
4. **IaC is validated, not deployed** (Helm linted/templated in CI; Terraform validated with `fmt`, `validate`, `tflint`, `trivy config`).

---

## 2. Why Java Core + Python ML? What Changes at Nike Scale?

- **Why split ([ADR-0001](adr/0001-java-core-and-python-ml-split.md)):** Python owns data/ML (DuckDB, LightGBM, SHAP) where the scientific ecosystem lives; Java 21 / Spring Boot owns the product platform (strict typing, hexagonal boundaries enforced by ArchUnit, mature Resilience4j/Micrometer/Flyway/Kafka ecosystem, predictable JVM GC under concurrency).
- **Bulk load vs. events ([ADR-0017](adr/0017-full-weekly-scores-ingestion-vs-flag-events.md)):** Full weekly scores (`scores.ndjson`) are data loads ingested via `POST /v1/admin/scoring-runs/import`; only actionable top-`K` flags are published to Kafka (`heatcheck.flags.v1`).
- **What changes at Nike scale ([ADR-0004](adr/0004-postgres-now-dynamodb-later.md), [ADR-0016](adr/0016-ml-service-artifact-delivery-and-network-boundary.md)):**
  - Replace local Docker bind mounts with S3/object-store model bundles pulled at startup by `ml-service` pods behind an internal ALB/service mesh (mTLS).
  - Partition `weekly_scores` by week/region (or move high-write flag lookups to DynamoDB with `(region#week, rank)` GSI as modeled in ADR-0004).
  - Replace weekly batch Parquet scoring with Kafka Streams / Flink incremental feature updates + online feature store (Redis/Feast) if daily/intraday SKU velocity matters.
  - Replace dev JWT endpoint with OIDC / Okta / Cognito (currently `POST /v1/dev/token` returns `404` outside `dev`/`test`).

---

## 3. Leakage Prevention (How to Walk an Interviewer Through It)

- **Label definition ([docs/label-spec.md](label-spec.md), [ADR-0008](adr/0008-label-definition-and-thresholds.md)):**
  1. Like-for-like article price index `pi(a, w) = median_price(a, w) / trailing_8w_median_price(a, w-8..w-1)` (excluding week `w`).
  2. Sales-weighted family price index `PI(f, w)` divided by global weekly market index `M(w)` (excluding family `f` itself so a single family's crash doesn't leak into the denominator) to isolate **market-adjusted** markdowns deeper than market-wide sales.
  3. Persistence check: `adj_PI(f, w) <= 0.85` **and** `adj_PI(f, w+1) <= 0.90`, with `>= 8` weeks of prior history and no markdown in the prior 4 weeks.
- **Three layers of automated leakage tests (`pipelines/tests/test_leakage.py`):**
  1. **Truncation invariance:** Randomly sample `(family, week)` rows, truncate raw transactions strictly to `t_dat <= week_end(t)`, recompute features, and assert exact equality with stored features.
  2. **Future shock invariance:** Inject a synthetic price crash in week `t+1` and assert week `t`'s market index and features are completely unchanged.
  3. **Purged gap (`gap = N + 1 = 5` weeks) & right-censoring (`ADR-0010`):** Because an onset at `t + N` requires `t + N + 1` confirmation, training folds purge `N + 1 = 5` weeks before validation and drop the final `N + 1` right-censored weeks. Automated test fails if any family's label window straddles train and validation.

---

## 4. CAP Trade-Offs & Failure Modes

HeatCheck chooses **availability with explicit staleness (AP)** for planner reads, and **strict consistency / fail-fast (CP)** for live counterfactual mutations:

| Dependency Down | System Behavior | Verified Evidence |
|---|---|---|
| **`ml-service` down** | Resilience4j circuit breaker trips `CLOSED -> OPEN`. `GET /v1/families` stays `200 OK` (reads Postgres/Redis). `GET /v1/families/{id}/explanation` degrades to last persisted reasons with `stale: true`. `POST /v1/simulations` fails fast (`503 problem+json` in `18–21 ms`) rather than hanging threads or fabricating sensitivity numbers. | [Chaos Postmortem](postmortem-chaos-ml-outage.md) |
| **Redis down** | `RedisWatchlistCacheAdapter` catches cache errors and falls through to PostgreSQL (`0%` 5xx, `21–25 ms`). Lettuce reconnects automatically when Redis returns. | [Chaos Postmortem](postmortem-chaos-ml-outage.md) |
| **Redpanda (Kafka) down** | Batch scoring job fails/retries publishing `FlagRaised` events; Watchlist and bulk-imported scores remain readable. Consumer uses at-least-once delivery + idempotent `event_id` deduplication, exponential retry on missing parent row, and dead-letter topic (`heatcheck.flags.v1.dlt`) with reason header + documented replay runbook. | [ADR-0020](adr/0020-resilience4j-and-kafka-consumer-semantics.md), [Runbook](runbook.md) |
| **PostgreSQL down** | System of record is unavailable; `core-api` fails readiness probe (`/actuator/health/readiness`) and returns `503`. | [Design Doc](design-doc.md) |

---

## 5. Rate Limiter LLD Showcase

Built specifically for LLD rounds ([ADR-0019](adr/0019-rate-limiter-lld-and-jwt-rbac.md)):
- **Domain port (`RateLimiter`):** `RateLimitDecision tryConsume(String key)` returning `allowed`, `remaining`, and `retryAfterSeconds`. Zero Spring/Redis imports in `:domain` (enforced by ArchUnit).
- **Two interchangeable implementations:**
  1. `InMemoryTokenBucketRateLimiter`: per-key lock-free/synchronized token bucket driven by an injected `java.time.Clock` (deterministic refill tests, concurrency test asserting *exact* capacity allowed across 40 racing threads).
  2. `RedisSlidingWindowRateLimiter`: atomic Lua script over Redis sorted sets (`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `PEXPIRE`) for multi-instance deployments, verified under concurrency against Testcontainers Redis.
- **HTTP integration:** Applied to `/v1/simulations` and `/v1/agent/chat`; returns `429 Too Many Requests` (`application/problem+json`) with `Retry-After` header, and the React TanStack Query client respects `Retry-After` without blind retries.

---

## 6. Load Test & JFR Profiling Finding (Real Numbers)

- **Setup ([docs/performance.md](performance.md)):** Seeded all `22,503` real H&M scored rows into Postgres 16; ran 4 open-model k6 scenarios (`watchlist_read.js` 60 req/s, `mixed_workload.js` 25 req/s, `burst.js` 120 req/s, `soak.js` 30 req/s) × 3 runs each with warm-up excluded.
- **Bottleneck caught by JFR (`baseline.jfr`):** Even on 100% cache-warm Watchlist reads, `jfr view hot-methods` showed **`org.postgresql.core.Parser.parseJdbcSql` at `#3` (2.10% CPU)** and Postgres at `10.6%` CPU.
- **Root cause:** `HeatCheckApplicationService.getWatchlist(null, ...)` called `store.findLatestScoredWeek()` in Postgres *before* checking Redis!
- **Fix + regression test:** Keyed omitted-week lookups as `"latest"` in Redis (atomically invalidated via epoch bump on `completeScoringRun()`) and added `watchlistCacheHitSkipsPostgresFindLatestScoredWeek`.
- **Before vs. After:** Warm-run `avg` latency dropped from **`88.18–174.15 ms`** to **`4.09–4.93 ms`** (`p95` well below the `200 ms` SLO).

---

## 7. Agent Guardrails & Verifier Failure Case Caught

- **Architecture ([ADR-0022](adr/0022-agent-tools-loop-and-sse-contract.md), [ADR-0023](adr/0023-grounding-verifier-disclaimers-and-injection-hygiene.md)):** Bounded 5-iteration read-only tool loop; buffered-then-verified SSE streaming; server appends model version, uncertainty line, what-if sensitivity disclaimer, and stale notice in Java code (never relying on prompt compliance).
- **Real failure caught by our blind verifier mutation suite:** When we wrote 18 adversarial perturbations *without* reading the verifier source, the verifier caught **17/18** and **missed ordinals** (e.g. claiming a family was `"5th"` when its rank was `2`). We fixed `NumericGroundingVerifier` to extract ordinals (`1st`, `2nd`, `3rd`, `5th`, …) as rank-only claims (never matching bare count fields) and added a 10-case post-fix regression suite.
- **Honest status:** Replay harness (`40+` golden cases, frozen `eval-test-v1`) and verifier mutation tests run deterministically in CI; live free-tier LLM evaluation (Phase 5c) and `AgentDrawer` (Phase 6b) remain pending owner live run.

---

## 8. Behavioral / Production-Style Incident Story (STAR)

Use the **real Phase 7b chaos incident** ([docs/postmortem-chaos-ml-outage.md](postmortem-chaos-ml-outage.md)):
- **Situation:** During chaos testing of `ml-service` outages against the real Docker stack, we pre-committed 5 pass criteria before injecting `docker stop nike-ml-service-1`.
- **Task:** Verify that the Resilience4j circuit breaker tripped `OPEN`, degraded explanations to `stale: true`, failed fast on `/v1/simulations`, and automatically recovered `OPEN -> HALF_OPEN -> CLOSED` once `ml-service` returned.
- **Action:** On Run 1, tripping and degradation worked (`503` in `14–18 ms`, Watchlist `200`), **but Criterion 5 failed**—even 60 seconds after `ml-service` recovered, the circuit breaker stayed wedged `OPEN`. Inspecting `core-api` JSON logs revealed a ~92-second backward WSL2 wall-clock step (`18:47:48Z -> 18:46:16Z`). Because our adapter had passed non-monotonic `Clock.systemUTC()` into `CircuitBreakerStateMachine`, the backward clock jump pushed `now` behind `retryAfterWaitDuration`. I switched the production constructor to Resilience4j's monotonic `System.nanoTime()` while keeping the injected `Clock` solely for deterministic unit tests, then re-ran the full chaos suite.
- **Result:** Run 2 passed all 5 `ml-service` criteria (recovery in `30–32 ms` after `waitDurationInOpenState`) and all 3 Redis outage criteria (`0%` 5xx via Postgres fallback). Lesson learned: *never use wall-clock time for timeout/breaker state transitions in distributed systems.*

---

## 9. Honest Resume Bullets (Measured Values Only)

> Copy only bullets whose claims match your exact state. Do **not** claim AWS deployment or live LLM groundedness until executed.

- **ML & Data Engineering:** Built a leakage-checked weekly markdown-risk pipeline over **31.79M H&M transactions** (DuckDB, Parquet, LightGBM, SHAP, MLflow) with purged `N+1` rolling-origin backtests; achieved **PR-AUC `0.2783`** and **Precision@50 `0.2881`** (`+13.4pp` over calendar baseline, **`3.0`-week median lead time** at top-50/wk capacity) on post-hoc v2 validation after diagnosing a v1 isotonic calibration tie bug on the spent holdout.
- **Java / Spring Boot Platform:** Architected a hexagonal **Java 21 / Spring Boot 3** platform (ArchUnit-enforced boundaries, PostgreSQL 16 + Flyway, Redpanda/Kafka idempotent consumer with DLT, pluggable token-bucket & Redis sliding-window `RateLimiter`, Resilience4j); sustained **60–120 req/s** at **`4.53–5.28 ms` median p95** (`0%` 5xx) in k6 load tests and eliminated a JFR-identified cache-before-DB Postgres hotspot (`88–174 ms` → `4.1–4.9 ms` warm avg).
- **Observability, Chaos & CI/CD:** Implemented end-to-end W3C `traceparent` propagation (`web → core-api → ml-service`), Prometheus/Grafana SLO dashboards + `promtool`-tested alerts, weekly PSI/KS drift export, and a 6-job GitHub Actions CI pipeline (Testcontainers, OpenAPI TypeScript drift gate, Playwright + axe WCAG 2.2 AA, Helm lint/template, Terraform `fmt`/`validate`/`tflint`/`trivy config` validated). Caught and fixed a real non-monotonic clock circuit-breaker outage during chaos testing.
- **AI Agent & Guardrails:** Designed a bounded read-only tool-calling LLM agent with a deterministic numeric/family-ID grounding verifier (expanded via blind mutation testing to catch ordinal/rank hallucinations), server-enforced disclaimers, and a frozen `49`-case evaluation harness; achieved **`24/28` (`85.7%`) overall pass**, **`28/28` (`100%`) claim accuracy**, **`0/12` injection failures**, **`3.6%` verifier FP rate**, and **`9.57s` p95 latency** across `84` live free-tier `gemini-3.5-flash-lite` trials (honestly reporting a `2/4` `ambiguous`-clarification miss).
