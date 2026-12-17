# ADR-0012: Bootstrap-CI-Derived Regression Tolerances and `metrics/baseline.json` v2

Status: Accepted (Post-hoc, holdout previously consumed)

## Context
In Phase 2 (`ADR-0010`), CI metric regression tolerances were set to arbitrary round constants (`-0.02` PR-AUC, `-0.05` Precision@K, `+0.02` Brier). Arbitrary constants are either too tight (causing flaky CI failures on benign refactors) or too loose (missing genuine regressions that exceed sampling noise).

## Decision
Derive CI regression tolerances directly from the measured **95% week-block bootstrap confidence interval half-widths** on the 4-fold H&M validation set (`lightgbm_oof_sigmoid` per ADR-0011):

$$\text{tolerance} = 0.5 \times \frac{\text{CI}_{97.5} - \text{CI}_{2.5}}{2} \approx 1\text{ bootstrap SE}$$

Measured from `data/features/phase25_diagnostics.json`:
- **PR-AUC (`0.2783`, 95% CI `[0.2273, 0.3188]`):** half-width = `0.0457` → **`pr_auc_max_drop = 0.0229`**
- **Precision@50 (`0.2881`, 95% CI `[0.2118, 0.3641]`):** half-width = `0.0761` → **`precision_at_k_max_drop = 0.0381`**
- **Brier score (`0.0817`, 95% CI `[0.0661, 0.1010]`):** half-width = `0.0174` → **`brier_max_increase = 0.0087`**
- **Median lead time (`3.0w`):** discrete weekly metric → **`median_lead_time_max_drop = 0.5`** weeks

Version `metrics/baseline.json` explicitly as **`"schema_version": "2.0"`**, recording:
1. `validation_v2_posthoc` (H&M validation metrics under `PooledOofCalibratedLgbm(method="sigmoid")` + top-K=50 flagging by `raw_score`, clearly marked `post_hoc_holdout_spent: true`).
2. `holdout_v1_frozen` (original Phase 2 v1 holdout metrics preserved verbatim — never re-run for tuning/selection).
3. `ci_benchmark` (deterministic synthetic benchmark using `PooledOofCalibratedLgbm(method="sigmoid")`, `raw_score` for ranking & top-K flagging, `calibrated_prob` for Brier) gated by `ci_tolerances` derived above.

## Alternatives Considered
- **Fixed `+-0.01` tolerances:** Too tight for `Precision@50` (whose 1 SE is `0.0381`) and too loose for `Brier` (whose 1 SE is `0.0087`).
- **Using full 95% CI half-width (~2 SE):** Too permissive for catching real ~1.5 SE regressions in CI.

## Consequences
- **Positive:** Every tolerance in `metrics/baseline.json` v2 is statistically grounded in the actual week-block sampling variance; Brier regression sensitivity tightened from `+0.0200` to `+0.0087`.
- **Negative:** Tolerances should be recomputed if the evaluation window or label spec changes in a future major version.
