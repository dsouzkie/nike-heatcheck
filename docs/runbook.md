# HeatCheck — Operational Runbook

Status: Active (Phase 4.1; Prometheus/Grafana alert links will be populated in Phase 7).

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
