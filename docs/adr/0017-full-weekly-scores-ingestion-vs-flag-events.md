# ADR-0017: Full Weekly Scores Ingestion (`scores.ndjson`) vs. Actionable `FlagRaised` Kafka Events

Status: Accepted

## Context
HeatCheck's weekly batch job (`heatcheck_ml.score_week`) scores all eligible product families (~4,000/week) and flags the top-`K` (`K = 50`) for planner triage. `FlagRaised` events on Kafka topic `heatcheck.flags.v1` cover only those top-`K` flagged families, yet the `core-api` watchlist (`GET /v1/families`) and detail timelines (`GET /v1/families/{id}`) must serve scores for *all* scored families.

## Decision
1. **Single bulk ingestion path (`scores.ndjson` → `POST /v1/admin/scoring-runs/import`):**
   - `score_week.py` writes `week=YYYY-MM-DD/scores.ndjson` (newline-delimited JSON, one object per scored family) alongside `scores.parquet` and `feature_snapshot.parquet`.
   - `core-api` exposes `POST /v1/admin/scoring-runs/import` (`ADMIN`-only) which parses NDJSON and batch-upserts into `families`, `model_versions`, and `weekly_scores`. **No Parquet reader is added to Java.**
   - **Malformed-line & size-limit policy (atomic fail-fast):** Every non-blank NDJSON line is parsed and schema-validated (required fields and types) *before* any database write. If any single line is malformed, the entire request is rejected with HTTP `400 problem+json` and zero rows are imported (no partial writes). Payloads exceeding 5 MB (`MAX_IMPORT_BYTES`) or 25,000 rows (`MAX_IMPORT_ROWS`) are rejected with HTTP `413 problem+json`. Duplicate imports of the same batch are idempotent (`ON CONFLICT DO UPDATE`).
2. **Workflow-semantics justification:**
   - **Full weekly scores are analytical catalog data loads:** every eligible family gets a weekly snapshot (`raw_score`, `calibrated_prob`, `rank`, `is_flagged`, `model_version`) for catalog browsing, historical timelines, and filtering (`minRisk` filters on `calibrated_prob`, sorted by `rank ASC`).
   - **`FlagRaised` events are actionable planner workflow events:** only the top-`K` flagged families enter the planner triage queue (`NEW → ACKNOWLEDGED / DISMISSED / RESOLVED`) with top-3 SHAP reasons and audit history. Separating catalog snapshots from workflow events keeps Kafka messages semantically meaningful and bounded to planner actions.
3. **Ordering & resilience:**
   - Standard batch execution order: (1) `POST /v1/admin/scoring-runs/import` loads all `weekly_scores`, (2) `score_week.py` publishes top-`K` `FlagRaised` events to `heatcheck.flags.v1`, (3) `POST /v1/admin/scoring-runs/{week}/complete` triggers Redis watchlist cache invalidation after both paths finish.
   - If a `FlagRaised` event arrives *before* its parent `(family_id, week_start, model_version)` row exists in `weekly_scores`, the Kafka consumer throws a retryable exception and retries with exponential backoff until the parent row lands (or routes to `heatcheck.flags.v1.dlt` after max retries).
4. **Reconciliation & UI source of truth:**
   - Reconciliation query (monitored operationally and exposed in runbook):
     ```sql
     SELECT ws.family_id, ws.week_start, ws.model_version
     FROM weekly_scores ws
     LEFT JOIN flags f
       ON f.family_id = ws.family_id
      AND f.week_start = ws.week_start
      AND f.model_version = ws.model_version
     WHERE ws.is_flagged = TRUE AND f.id IS NULL;
     ```
   - **UI source of truth:** The UI trusts `weekly_scores` for watchlist ranking, `raw_score`, `calibrated_prob`, and historical timelines, and trusts `flags` for planner workflow status (`NEW`, `ACKNOWLEDGED`, `DISMISSED`, `RESOLVED`) and disposition notes.
5. **Rerun behavior & idempotency:**
   - **Same `(family_id, week_start, model_version)` redelivery:** `weekly_scores` upserts idempotently; `flags` deduplicates on `event_id` (UUIDv5) and **never resets** an `ACKNOWLEDGED`, `DISMISSED`, or `RESOLVED` flag back to `NEW`.
   - **Rerun with a new `model_version` for the same `(family_id, week_start)`:** Inserts new versioned rows into `weekly_scores` (PK `(family_id, week_start, model_version)`) and promotes the new `model_version` as active in `model_versions` so watchlist queries read the latest active version. Prior planner dispositions (`ACKNOWLEDGED`/`DISMISSED`) on the same `(family_id, week_start)` are preserved and carried forward rather than overwritten to `NEW`.

## Alternatives Considered
- **Publishing all ~4,000 families per week to `heatcheck.flags.v1`:** Blurs actionable planner alerts with bulk data loads.
- **Reading Parquet directly in `core-api` (Hadoop/Avro/Arrow JVM dependencies):** Heavy dependency footprint and JVM memory overhead for a simple ~4k-row/week table.

## Consequences
- **Positive:** Zero Parquet dependencies in Java; clean separation of catalog snapshots vs. planner workflow events; resilient to out-of-order Kafka delivery; explicit reconciliation query and rerun semantics.
- **Negative:** Weekly batch orchestration runs two steps (HTTP import + Kafka publish) followed by completion cache invalidation.
