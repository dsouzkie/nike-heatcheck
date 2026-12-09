# ADR-0010: Backtesting Protocol, Purged Gap (N+1), Calibration Slice, and CI Metric Gates

Status: Accepted

## Context
HeatCheck predicts market-adjusted markdown onsets within $N = 4$ weeks (`docs/label-spec.md`). Because an onset at week $t + N$ requires a 2-week persistence check at week $t + N + 1$ (`PI(f, t + N + 1) <= 0.90`), the forward target `y_Nw(f, t)` depends on price data up to week $t + N + 1$. Standard $k$-fold cross-validation or even a gap of only $N$ weeks leaks future persistence information across the train/validation boundary. Similarly, fitting probability calibration on the same validation fold used to tune hyperparameters or report metrics produces optimistic Brier scores.

## Decision
1. **Right-censoring (`N + 1` weeks):** Drop the final $N + 1$ weeks of the dataset for horizon $N$ (`5` weeks for $N = 4$, `3` for $N = 2$, `7` for $N = 6$) so every evaluated row has a complete, uncensored persistence window.
2. **Purged rolling-origin expanding-window splits (`gap >= N + 1`):**
   - Reserve the final **12 uncensored eligible weeks** as an untouched holdout (evaluated once after all modeling/threshold decisions are frozen). Note explicitly in `docs/evaluation-report.md` that this holdout spans summer 2020 and **excludes the December winter sale**.
   - Partition prior weeks into **4 expanding rolling-origin validation folds** (8 weeks each), each separated from its training set by a purged gap of **`gap = N + 1 = 5` weeks** so no family's `(t, t + N + 1]` label window can ever straddle train and validation/holdout.
   - Enforce this invariant with an automated unit test (`test_splits.py`) that fails if any family's label window straddles train and test.
3. **Separate calibration slice:** Within each fold (and before final holdout scoring), carve out a dedicated **4-week chronological calibration slice** from the tail of the training window, separated from the core training rows by a `gap = N + 1 = 5` week purge, to fit probability calibration (Platt / isotonic) strictly out-of-sample relative to both core model training and validation evaluation.
4. **Statistical rigor:** Report per-fold results, overall and stratified slices (pre-COVID `< 2020-03-01` vs. COVID `>= 2020-03-01`; recently launched `< 26w` vs. established `>= 26w`), 95% week-block bootstrap confidence intervals, and the base-rate reference.
5. **SHAP explanation units:** `TreeExplainer` attributions are reported explicitly in **log-odds** units (never unlabeled probabilities), with deterministic text templates generated from numbers.
6. **CI metric regression gate (`metrics/baseline.json`):**
   - Full-dataset H&M metrics are committed in `metrics/baseline.json` for transparency and reproducibility (`make eval`).
   - Because GitHub Actions CI does not have access to the 3.5 GB Kaggle dataset, CI runs `heatcheck_ml.check_regression` on a **deterministic synthetic benchmark dataset** (fixed seed) and fails if metrics regress beyond explicit tolerances:
     - `pr_auc`: max allowed regression `-0.02`
     - `precision_at_k`: max allowed regression `-0.05`
     - `median_lead_time_weeks`: max allowed regression `-0.5` weeks
     - `brier_score`: max allowed increase `+0.02`

## Alternatives Considered
- **Gap of `N` weeks instead of `N + 1`:** Rejected because the 2-week persistence check at `t + N + 1` leaks 1 week across the boundary.
- **Fitting calibration on validation folds:** Rejected because it overfits validation Brier score and threshold selection.
- **Skipping CI regression gate because raw H&M data is not in Git:** Rejected; a deterministic synthetic benchmark still catches broken feature wiring, inverted signs, or pipeline regressions on every PR.

## Consequences
- **Positive:** Zero label-window overlap across splits; honest out-of-sample calibration; reproducible per-fold and holdout reporting; fast deterministic CI gate.
- **Negative:** Using `gap = 5` and a 4-week calibration slice slightly reduces the number of core training weeks on early folds.
- **Follow-ups:** Record measured results in `docs/evaluation-report.md` and `metrics/baseline.json` in Phase 2.
