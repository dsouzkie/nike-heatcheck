# ADR-0027: Observability Stack, Trace Propagation, Cardinality Rules & Pre-Committed SLOs

Status: Accepted

## Context
HeatCheck is a polyglot platform (`web` React SPA → `core-api` Java 21 / Spring Boot → `ml-service` Python FastAPI, backed by PostgreSQL, Redis, and Redpanda). To operate it like a production service—and evaluate Phase 7b load and chaos runs honestly—we need correlated distributed traces, low-cardinality RED metrics, structured JSON logs, Grafana dashboards, and pre-committed SLOs/alerts locked **before** running any load tests.

## Decision
1. **Open-Source Observability Stack:**
   - **Tracing:** W3C `traceparent` header propagated end-to-end (`web` → `core-api` → `ml-service`), with OpenTelemetry Collector (`deploy/observability/otel-collector-config.yaml`) as the telemetry sink.
   - **Structured Logging:** JSON logs in both `core-api` (`logback-spring.xml`) and `ml-service` carrying `trace_id` and `span_id` fields for Loki log correlation (open analogue of Splunk-style trace search).
   - **Metrics & Visualization:** Prometheus scraping `core-api` (`/actuator/prometheus`) and `ml-service` (`/metrics`), with committed Grafana JSON dashboards (`service-health.json`, `ml-health.json`, `agent-quality.json`).
2. **Strict Metric Cardinality Rules:**
   - **Never** attach unbounded identifiers (`family_id`, `user_id`, `idempotency_key`, `event_id`) as Prometheus metric labels.
   - HTTP server metrics use normalized Spring MVC route templates (e.g., `/v1/families/{id}`, `/v1/families/{id}/explanation`), never raw path values.
3. **Pre-Committed SLOs & Error Budgets (Locked Before Phase 7b Load Tests):**
   - **Watchlist Read Latency SLO (`GET /v1/families`):** `p95 < 200 ms` over a 30-day rolling window.
   - **API Availability SLO (`core-api` 5xx-free):** `99.5%` over 30 days (error budget = `0.5%`, ≈ `3.6 hours` / 30 days).
     - Fast burn alert (`critical`): `5xx` rate `> 7.2%` (`14.4x` budget burn) over `5m` and `1h`.
     - Slow burn alert (`warning`): `5xx` rate `> 3.0%` (`6x` budget burn) over `30m` and `6h`.
   - **Weekly Scoring Batch SLO:** Batch scoring + import completes within `15 minutes`.
   - **Resilience & Messaging Alerts:**
     - `MlServiceCircuitBreakerOpen`: Resilience4j circuit breaker state `OPEN` for `>= 1m`.
     - `KafkaFlagConsumerLagHigh`: Consumer group lag `> 500` records for `>= 5m`.
     - `ModelDriftCritical`: Max feature or score `PSI >= 0.25` (see ADR-0028).
     - `AgentLlmFailureRateHigh`: Defined structurally; thresholds & live firing **pending live Phase 5c results**.
4. **Alert Rule Verification in CI:**
   - Every Prometheus alert rule in `deploy/observability/alerts.yml` is unit-tested via `promtool test rules deploy/observability/alerts.test.yml` in GitHub Actions CI.

## Alternatives Considered
- **Proprietary APMs (New Relic / SignalFx / Splunk):** Require paid accounts; Prometheus + Grafana + Loki + OpenTelemetry provide identical concepts (RED metrics, trace-correlated JSON logs, SLO burn alerts) locally and reproducibly.
- **Unbounded `family_id` labels:** Would create `4,000+` time series per metric and cause Prometheus cardinality explosion.

## Consequences
- **Positive:** One `trace_id` correlates every browser request across `core-api` and `ml-service` logs; SLOs are locked before load testing; alert expressions cannot silently break in CI.
- **Negative:** Agent quality dashboard panels and LLM failure-rate alerts remain `pending live results` until Phase 5c live runs complete.
