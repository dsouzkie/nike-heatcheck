# ADR-0015: Native LightGBM Artifact Format, Training Cutoff, and `p1 / p99` Counterfactual Bounds

Status: Accepted

## Context
Serializing ML models with Python `pickle` couples `ml-service` to exact Python/scikit-learn/LightGBM internal class layouts and introduces deserialization security risks. Additionally, `/whatif` counterfactual edits must be bounded to prevent tree-model extrapolation outside the training support, where extreme single-row outliers (`min`/`max`) can still allow unrealistic inputs. Finally, the Phase 2 final holdout (`2020-06-01`–`2020-08-17`) is **spent** and must remain excluded from production model training for honest lineage.

## Decision
1. **Native LightGBM + JSON bundle (no pickle):**
   - Export models as a versioned directory (`data/models/<model_version>/`) containing:
     - `model.txt`: Native LightGBM Booster text artifact (`booster.save_model(...)`), loaded directly via `lightgbm.Booster(model_file=...)`.
     - `metadata.json`: Plain JSON storing `schema_version`, `model_version`, `feature_columns`, `sigmoid_calibrator` (`coef`, `intercept`), `feature_bounds_p1_p99`, `training_window` (`train_start`, `train_end`, `data_cutoff`), `holdout_status`, and `created_at`.
2. **Explicit training window & data cutoff:**
   - The Phase 3 serving model (`lgbm-oof-sigmoid-v2`) is trained strictly on eligible rows up to **`data_cutoff = 2020-04-20`** (`train_start = 2018-11-12`, `train_end = 2020-04-20`), preserving the full `gap = 5` week purge before the spent holdout (`2020-06-01`–`2020-08-17`). The holdout remains untouched (`holdout_status = "spent_excluded_from_training"`).
3. **`p1 / p99` counterfactual bounds for `/whatif`:**
   - Compute per-feature **1st percentile (`p1`)** and **99th percentile (`p99`)** over non-null training rows and store them in `metadata.json`.
   - `POST /whatif` rejects with HTTP `422 Unprocessable Entity` any edit that pushes a feature outside `[p1, p99]`, preventing extrapolation into sparse outlier tails.

## Alternatives Considered
- **Python `pickle` / `joblib`:** Rejected due to arbitrary code execution risk on untrusted artifacts and brittle cross-version compatibility.
- **Using raw `[min, max]` for `/whatif` bounds:** Rejected because a single extreme outlier in 364k rows (e.g., `velocity_ratio = 50.0`) would allow unrealistic counterfactual edits.

## Consequences
- **Positive:** Portable, human-inspectable `metadata.json` + native LightGBM `model.txt`; exact `1e-9` training-serving parity verified by automated skew test; realistic `p1 / p99` counterfactual guardrails; crystal-clear training-window lineage.
- **Negative:** Requires a tiny (~10-line) pure-NumPy sigmoid calibration helper in `ml-service` using `coef` and `intercept` from `metadata.json` (which is simpler and faster than unpickling `LogisticRegression`).
