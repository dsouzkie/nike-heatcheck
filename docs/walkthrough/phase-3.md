# Phase 3 Walkthrough: ML Service & Weekly Scoring Job

This walkthrough explains the stateless FastAPI inference service (`ml-service/`), native LightGBM artifact export, weekly batch scoring job, training-serving skew test, and real HTTP latency benchmark.

---

## 1. What Was Built

1. **Native LightGBM + JSON Artifact Bundle (`pipelines/src/heatcheck_ml/export_model.py` → ADR-0015)**
   - Replaced Python `pickle` with a portable native LightGBM Booster (`model.txt`) + `metadata.json` bundle (`data/models/lgbm-oof-sigmoid-v2/`).
   - Trained strictly on eligible rows up to `data_cutoff = 2020-04-20` (`299,662` rows, `train_start = 2018-11-12`), preserving the 5-week purge before the spent holdout (`holdout_status = "spent_excluded_from_training"`).
   - Stores exact sigmoid calibrator parameters (`coef`, `intercept`) and per-feature **`[p1, p99]`** training bounds for counterfactual validation.

2. **Stateless FastAPI Inference Service (`ml-service/` → ADR-0011, ADR-0014)**
   - `GET /health`: returns `status`, `model_version`, and `artifact_format`.
   - `POST /score`: returns `raw_score`, `calibrated_prob`, `model_version`, and `rank_in_request` (1-indexed within the request batch; authoritative global weekly rank/flags live in the weekly scoring job).
   - `POST /explain`: accepts `(family_id, week)` (reading from `feature_snapshot.parquet`, HTTP 404 if missing) or direct `features`; returns deterministic SHAP `TreeExplainer` reasons in explicit **`log-odds`** units.
   - `POST /whatif`: accepts `(family_id, week)` or direct `features` + `edits`, recomputes dependent `variant_growth_4w` when `active_variants` is scaled, rejects edits outside training **`[p1, p99]`** bounds with **HTTP 422**, and returns `"Model sensitivity analysis, not causal effect."`.
   - Exported and committed `ml-service/openapi.json` (verified by `test_openapi_contract_matches_committed_file`).

3. **Weekly Batch Scoring Job (`pipelines/src/heatcheck_ml/score_week.py` → ADR-0014)**
   - Scores all eligible families for a target week, assigns authoritative global weekly `rank` (`raw_score` desc, `family_id` asc), marks `is_flagged = (rank <= K)` (default `K = 50`), and persists both `scores.parquet` and an immutable `feature_snapshot.parquet`.
   - Emits `FlagRaised` events (`schema_version = "1.0"`, deterministic `uuid5` `event_id` from `family_id:week_start:model_version`) keyed by `family_id` to Kafka topic `heatcheck.flags.v1` (or local JSONL dry-run).
   - Verified on real H&M week `2020-05-25`: scored `4,292` eligible families and flagged top `50`.

4. **Packaging (`ml-service/Dockerfile` & `docker-compose.yml`)**
   - Multi-stage build on pinned `python:3.12.8-slim-bookworm`, installs `libgomp1` (LightGBM OpenMP runtime), runs as non-root `appuser`, includes `HEALTHCHECK`, wired into `docker-compose.yml`.

---

## 2. Measured Verification Results

- **Training-Serving Skew (`ml-service/tests/test_training_serving_skew.py`):**
  - Service `/score` (`raw_score` & `calibrated_prob`) matches offline `PooledOofCalibratedLgbm` within **`<= 1e-9`** across 25 rows (including `NaN` features).
- **API-vs-Job Flag Agreement (`pipelines/tests/test_score_week.py`):**
  - `POST /score` on the full weekly cohort matches `score_week` on `raw_score` (`<= 1e-9`), `calibrated_prob` (`<= 1e-9`), exact rank, and top-`K` flag set.
- **Real `uvicorn` HTTP Latency Benchmark (`ml-service/scripts/bench_score.py`):**
  - **Hardware:** `Windows-11-10.0.22621-SP0`, Intel 24-core CPU, Python `3.13.7`
  - **Cold start (process spawn → `/health` 200):** `2,828.2 ms`
  - **Single-family `POST /score` (200 measured HTTP requests, 20 warm-up excluded):**
    - **p50:** `1.17 ms` | **p95:** `1.26 ms` (acceptance bar `< 150 ms`) | **p99:** `1.44 ms`

---

## 3. Interview Talking Points from Phase 3

- **"Why separate `rank_in_request` on `/score` from authoritative weekly `rank` in the batch job?"**
  - A stateless `/score` endpoint only sees the items in one HTTP call. Making the weekly batch job the single authority for global weekly ranks/flags—while verifying exact `1e-9` score parity and cohort flag agreement in tests—prevents split-brain ranking bugs.
- **"Why persist `feature_snapshot.parquet` alongside `scores.parquet`?"**
  - When a planner opens `/explain` or runs `/whatif` days later, reading the exact frozen feature vector used during weekly scoring guarantees zero feature drift and avoids re-running heavy DuckDB aggregations on the hot request path.
- **"Why native `model.txt` + `metadata.json` instead of `pickle`?"**
  - `pickle` is unsafe for untrusted artifacts and fragile across library upgrades. LightGBM's native text format + plain JSON calibrator/bounds is auditable, portable, and achieved `< 1e-9` training-serving skew at `1.26 ms` p95 HTTP latency.
