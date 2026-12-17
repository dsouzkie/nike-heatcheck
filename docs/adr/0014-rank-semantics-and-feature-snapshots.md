# ADR-0014: Authoritative Weekly Ranking, Feature Snapshots, and Stateless `/score`, `/explain`, `/whatif` Contracts

Status: Accepted

## Context
Two subtle serving inconsistencies arise if a stateless `/score` API tries to compute global weekly ranks or if `/explain` and `/whatif` require callers to reconstruct 29 point-in-time features from scratch:
1. **Rank semantics:** A single-family HTTP request to `POST /score` only sees 1 family, not all ~3,929 eligible families in that week. Returning a field named `rank = 1` or `is_flagged = true` from a single-family request would be misleading and inconsistent with the weekly top-`K` (`K = 50`) triage queue.
2. **Feature drift between batch scoring and interactive explanation/what-if:** When a planner clicks a flagged family in `core-api` and calls `/explain` or `/whatif`, recomputing features live from raw transactions risks schema/version skew and adds heavy DuckDB latency.

## Decision
1. **Authoritative weekly rank & flags live in the weekly batch scoring job (`heatcheck_ml.score_week`):**
   - The weekly job scores the entire eligible cohort for `week_start`, assigns the authoritative global `rank` (`1..N` ordered by `raw_score` descending, deterministic tie-breaking by `family_id` ascending), marks `is_flagged = (rank <= K)` (default `K = 50`), and publishes `FlagRaised` events to `heatcheck.flags.v1` with deterministic `event_id = uuid5(NAMESPACE, f"{family_id}:{week_start}:{model_version}")` and `schema_version = "1.0"`.
   - `POST /score` is stateless and returns `raw_score`, `calibrated_prob`, `model_version`, and **`rank_in_request`** (1-indexed within the submitted batch only; `1` for single-item requests). We verify via an automated test that `POST /score` on the full weekly cohort produces identical top-`K` flags (`rank_in_request <= K`) as the weekly job.
2. **Weekly job persists an immutable feature snapshot:**
   - For each scored week, the weekly job writes:
     - `data/scores/week=YYYY-MM-DD/scores.parquet` (authoritative scores, ranks, flags, `model_version`)
     - `data/scores/week=YYYY-MM-DD/feature_snapshot.parquet` (exact 29 feature values used for scoring each family that week)
   - `POST /explain` and `POST /whatif` accept `(family_id, week)` and read the exact persisted feature vector from `feature_snapshot.parquet` (returning HTTP 404 if absent), while also supporting an optional direct `features` payload for stateless unit/contract testing.

## Alternatives Considered
- **Having `/score` query PostgreSQL to compute global weekly rank on every request:** Violates statelessness of `ml-service` and couples inference latency to operational DB load.
- **Passing all 29 raw features from the frontend on every `/explain` or `/whatif` call:** Exposes internal ML feature plumbing to the UI and risks client-side tampering or staleness.

## Consequences
- **Positive:** Zero ambiguity between batch-authoritative weekly ranks and ad-hoc API scoring; zero feature skew between weekly scores, SHAP explanations, and counterfactual simulations; deterministic `uuid5` event IDs guarantee idempotent Kafka replay.
- **Negative:** Requires shared read access (volume or object store) to `data/scores/week=*/feature_snapshot.parquet` for `ml-service`.
- **Follow-ups:** Enforce training-serving skew (`<= 1e-9`) and API-vs-job cohort flag agreement in `ml-service/tests/`.
