# ADR-0028: Weekly Feature & Score Drift Detection (PSI/KS) and Prometheus Export Path

Status: Accepted

## Context
HeatCheck scores product families weekly via a batch Python job (`score_week.py`). Because retail demand and assortment structure shift seasonally (and abruptly during shocks like COVID-19), we need automated weekly drift detection on both input features and predicted score distributions, exported to Prometheus for alerting and surfaced on `GET /v1/model/metrics`.

## Decision
1. **Prometheus Export Path for Batch Jobs — JSON Artifact Read & Exported by `core-api` (No Pushgateway):**
   - The batch drift script (`pipelines/src/heatcheck_ml/drift.py`) writes a deterministic JSON report (`metrics/drift_latest.json`).
   - `core-api` reads `metrics/drift_latest.json` and exposes low-cardinality Micrometer gauges on `/actuator/prometheus`:
     - `heatcheck_drift_max_psi`
     - `heatcheck_drift_score_psi`
     - `heatcheck_drift_feature_psi{feature="<feature_name>"}` (bounded to the 29 model features)
     - `heatcheck_drift_feature_ks{feature="<feature_name>"}`
     - `heatcheck_drift_status_code` (`0 = OK`, `1 = WARN`, `2 = CRITICAL`, `-1 = INSUFFICIENT_SAMPLES`)
   - `GET /v1/model/metrics` returns the real `driftStatus` and summary from `metrics/drift_latest.json` instead of `"TBD"`.
   - **Why not Prometheus Pushgateway?** Pushgateway retains stale metrics indefinitely if a batch job stops running, adds another container to manage, and is discouraged by Prometheus docs when a long-lived service already owns the domain state.
2. **Fixed Reference Bins & Comparison Scope:**
   - **Reference window:** Serving model training window (`week_start <= 2020-04-20`, matching `lgbm-oof-sigmoid-v2`).
   - **Fixed bin edges:** 10 quantile (decile) bin edges computed once on the training reference per numeric feature (with outer edges `-inf` / `+inf` so out-of-range values fall into the boundary bins), stored in `drift_reference.json`.
   - **Target weeks compared:** Each post-cutoff scored week (`2020-04-27` through `2020-05-25`, 5 out-of-sample weeks) compared individually against the fixed training reference, with the latest week (`2020-05-25`) reported as `latest` in `metrics/drift_latest.json`.
3. **Edge-Case & Statistical Rules:**
   - **Minimum samples:** Require `>= 200` finite (non-NaN) rows per feature/week. If `< 200`, set feature status to `INSUFFICIENT_SAMPLES` and exclude from alert triggers.
   - **NaN handling:** Compute `ref_missing_rate` and `cur_missing_rate` separately; compute PSI and two-sample KS strictly over finite values.
   - **Empty-bin smoothing:** Clamp bin proportions with `epsilon = 1e-6` before renormalizing so `ln(p / q)` never divides by zero or produces `inf`/`NaN`.
   - **Constant features (zero variance):** If reference values are constant (`< 2` distinct quantile edges), report `PSI = 0.0` when all current finite values equal the constant, or flag `CONSTANT_REFERENCE_SHIFTED` (`PSI` capped at `1.0`, `KS` computed normally) if current values deviate.
4. **Thresholds & Honest Scope of Shifted-Dataset Test:**
   - `PSI < 0.10` → `OK`
   - `0.10 <= PSI < 0.25` → `WARN`
   - `PSI >= 0.25` → `CRITICAL` (triggers `ModelDriftCritical` Prometheus alert)
   - **Important caveat:** The automated test using a deliberately shifted dataset proves **end-to-end calculation and alert wiring only**; it does **not** validate that `0.10` / `0.25` are optimal business thresholds for fashion markdown onset.

## Alternatives Considered
- **Prometheus Pushgateway:** Extra stateful service with stale-metric hazards.
- **Dynamic bins recomputed each week:** Breaks PSI comparability across weeks.

## Consequences
- **Positive:** Zero extra infrastructure; deterministic, reproducible drift JSON committed/mounted cleanly; handles empty bins, NaNs, constant features, and small samples safely.
- **Negative:** Requires mounting/updating `metrics/drift_latest.json` when new weekly batch runs execute (solved via shared volume or object store in production).
