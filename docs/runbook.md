# HeatCheck — Operational Runbook

Status: Active (Phase 7a — wired to `deploy/observability/alerts.yml` and Grafana dashboards).

---

## 1. Dead-Letter Topic (`heatcheck.flags.v1.dlt`) Inspection & Replay Procedure

### Symptoms
- Messages appear on Kafka/Redpanda topic `heatcheck.flags.v1.dlt`, OR
- `GET /v1/admin/scoring-runs/{week}/reconciliation` returns `missingFlagCount > 0`.

### Step 1: Inspect DLT Messages and Reason Headers
Every DLT record carries `x-heatcheck-dlt-reason` alongside Spring Kafka's standard `kafka_dlt-exception-fqcn` and `kafka_dlt-exception-message` headers:

```bash
rpk topic consume heatcheck.flags.v1.dlt --num 20 --format '%k | %h | %v\n'
```

| `x-heatcheck-dlt-reason` | Root Cause | Action |
|---|---|---|
| `MISSING_PARENT_SCORE` | `FlagRaised` arrived before `POST /v1/admin/scoring-runs/import` populated `weekly_scores`, and retries exhausted. | Re-run the bulk import for that week (Step 2), then replay (Step 3). |
| `UNSUPPORTED_SCHEMA_VERSION` | Producer emitted an incompatible major `schema_version` (e.g. `2.x`). | Do **not** replay until `core-api` is upgraded to support that major schema. |
| `MALFORMED_PAYLOAD` | Poison pill / corrupt JSON. | Archive payload for postmortem; do **not** replay. |
| `CONSUMER_ERROR` | Transient Postgres outage exceeded retry budget. | Confirm Postgres health, then replay (Step 3). |

### Step 2: Fix Upstream State (for `MISSING_PARENT_SCORE`)
Re-import the week's `scores.ndjson` (idempotent `ON CONFLICT DO UPDATE`):

```bash
curl -X POST "http://core-api:8080/v1/admin/scoring-runs/import?dataCutoff=2020-05-25" \
  -H "Authorization: Bearer $ADMIN_JWT" \
  -H "Content-Type: application/x-ndjson" \
  --data-binary @data/scores/week=2020-05-25/scores.ndjson
```

### Step 3: Replay Eligible DLT Records
Because `FlagRaisedConsumer` deduplicates on `(family_id, week_start, model_version)` and **never resets** `ACKNOWLEDGED` / `DISMISSED` / `RESOLVED` flags back to `NEW`, replaying valid `MISSING_PARENT_SCORE` or `CONSUMER_ERROR` records back to `heatcheck.flags.v1` is safe and idempotent:

```bash
# Filter for MISSING_PARENT_SCORE records from the affected offset range and republish
rpk topic consume heatcheck.flags.v1.dlt --offset <start>:<end> --format '%k\t%v\n' \
  | rpk topic produce heatcheck.flags.v1 -f '%k\t%v\n'
```

### Step 4: Verify Reconciliation & Invalidate Cache
```bash
curl -H "Authorization: Bearer $ADMIN_JWT" \
  "http://core-api:8080/v1/admin/scoring-runs/2020-05-25/reconciliation"
# Expect: {"week":"2020-05-25","missingFlagCount":0,"missingFamilyIds":[]}

curl -X POST -H "Authorization: Bearer $ADMIN_JWT" \
  "http://core-api:8080/v1/admin/scoring-runs/2020-05-25/complete"
```

---

## 2. `ml-service` Circuit Breaker Open / Degraded Mode
- **Symptoms:** `GET /v1/families/{id}/explanation` returns `"stale": true`; `POST /v1/simulations` returns HTTP `503 application/problem+json`.
- **Diagnosis:** Check `ml-service` `/health` endpoint and container logs. Note that HTTP `422` out-of-range what-if edits do **not** trip the circuit breaker.
- **Recovery:** Once `ml-service` recovers, the Resilience4j circuit breaker transitions `OPEN → HALF_OPEN → CLOSED` automatically after `waitDurationInOpenState` (default `10s`) and `2` successful probe calls.

---

## 3. Watchlist p95 Latency SLO Breach (`WatchlistP95LatencyHigh`)
- **Symptoms:** `GET /v1/families` p95 latency exceeds `200 ms` for `>= 5m` on `service-health.json`.
- **Diagnosis:**
  1. Check Redis cache hit ratio and Redis latency (`redis-cli --latency`).
  2. Check Postgres slow queries and confirm the composite index on `weekly_scores(week_start, rank)` is being used (`EXPLAIN ANALYZE`).
  3. Correlate slow requests by `trace_id` in Loki JSON logs (`service="core-api"`).
- **Mitigation / Rollback:** Verify Redis is healthy (or flush corrupted cache keys); scale `core-api` replicas or roll back the latest `core-api` image if a query regression was introduced.

---

## 4. Core API Availability SLO Burn (`CoreApiErrorBudgetFastBurn`)
- **Symptoms:** `core-api` HTTP `5xx` rate exceeds `7.2%` (`14.4x` burn on the `99.5%` / 30-day availability SLO).
- **Diagnosis:**
  1. Inspect `service-health.json` by normalized `uri` and `status` (`500` vs `503`).
  2. Filter Loki logs by `level="ERROR"` and pivot on `trace_id` across `core-api` and `ml-service`.
  3. Check Postgres connection pool exhaustion (HikariCP active/pending connections) and `MlServiceCircuitBreakerOpen`.
- **Mitigation / Rollback:** If `503`s are isolated to `/v1/simulations` during an `ml-service` outage, follow Section 2. If `500`s began after a deploy, roll back `core-api` to the previous release tag.

---

## 5. Kafka Flag Consumer Lag High (`KafkaFlagConsumerLagHigh`)
- **Symptoms:** `heatcheck.flags.v1` consumer lag exceeds `500` records for `>= 5m`.
- **Diagnosis:** Check Redpanda broker health (`rpk cluster health`), Postgres write latency, and whether `MISSING_PARENT_SCORE` retries are backing up the consumer.
- **Mitigation:** If caused by missing parent scores, run Step 2 of Section 1 (`POST /v1/admin/scoring-runs/import`) so queued flag events succeed immediately.

---

## 6. Model Feature or Score Drift (`ModelDriftWarn` / `ModelDriftCritical`)
- **Symptoms:** `heatcheck_drift_max_psi >= 0.10` (WARN) or `>= 0.25` (CRITICAL) on `ml-health.json`.
- **Diagnosis:**
  1. Inspect `metrics/drift_latest.json` and the `Per-Feature PSI` panel to identify whether drift is concentrated in volume/channel features (e.g., seasonal surge or shock) or `score_drift` (`raw_score` PSI/KS).
  2. Confirm whether `n_finite >= 200` and check `cur_missing_rate` for upstream pipeline null regressions.
- **Mitigation:** If upstream data pipeline broke (null spike), fix ingest/features and re-score the week. If genuine retail regime shift occurred, schedule model retraining and backtest evaluation; do not silently raise PSI thresholds.

---

## 7. Agent LLM Failure Rate High (`AgentLlmFailureRateHigh` — Pending Live Results)
- **Status:** Threshold tuning and live alert validation are **pending Phase 5c live evaluation runs**.
- **Diagnosis:** Check provider HTTP `429`/timeout rates, `returned_model_id` drift, and daily spend cap status.
- **Mitigation:** Fail closed (return structured SSE `error` event with `PROVIDER_ERROR` or `RATE_LIMITED`); planner watchlist, SHAP explanations, and What-If remain unaffected.
