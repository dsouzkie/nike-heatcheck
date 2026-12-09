# Phase 2 Walkthrough: Modeling & Honest Backtest

This walkthrough explains how Phase 2 trained, calibrated, explained, and honestly evaluated LightGBM against four baselines on the frozen market-adjusted onset label (`docs/label-spec.md`).

---

## 1. What Was Built

1. **Pre-Committed Evaluation Criteria & ADR-0010 (`d5f398d`, committed BEFORE any model ran)**
   - Measured actual weekly eligible counts (`3,929` median eligible families/week, `322.5` median positives/week) to pre-commit **`K = 50`** as the primary weekly review capacity, with multi-capacity reporting across `K ∈ {20, 50, 100, 200}`.
   - Enforced **`N + 1 = 5` week right-censoring** and **`gap = N + 1 = 5` week purging** (because a markdown onset at `t + 4` requires the 2-week persistence check at `t + 5`).
   - Added a **dedicated 4-week calibration slice** separated by `gap = 5` from both core training and validation evaluation.

2. **TDD Backtesting Infrastructure (`pipelines/src/heatcheck_ml/`)**
   - `splits.py` + `test_splits.py`: 4 expanding rolling-origin validation folds + final 12-week untouched holdout, with `assert_no_label_window_straddle` failing if any family's `(t, t + N + 1]` window overlaps train and eval.
   - `metrics.py` + `test_metrics.py`: `PR-AUC`, multi-capacity `Precision@K` / `Recall@K`, `Brier score`, base-rate references, 95% week-block bootstrap CIs, and strict prior-week `first_flag` lead time.
   - `baselines.py` + `test_baselines.py`: `VelocityDropBaseline`, `CalendarAgeBaseline`, `SaleWeekCalendarBaseline` (with sale-week proximity + prior-year onset), and `LogisticBaseline`.
   - `train.py` + `explain.py` + `test_explain.py`: `CalibratedLgbmModel` (Platt/isotonic selected strictly on the calibration slice), bounded Optuna tuning on validation folds only, and SHAP `TreeExplainer` templated reasons with explicit **`log-odds`** units.
   - `evaluate.py` + `check_regression.py` + `test_check_regression.py`: Full backtest + MLflow logging + `metrics/baseline.json` + deterministic CI regression gate wired into `.github/workflows/ci.yml`.

---

## 2. Honest Results Summary (Real H&M Dataset, `364,528` Eligible Rows)

- **Rolling Validation (4 folds, `2019-10-21`–`2020-05-25`, base rate `0.1001`):**
  - `lightgbm` beat every baseline on every fold and every stratified slice:
    - **PR-AUC:** `0.2540` `[0.1974, 0.2969]` vs. `calendar_age` `0.1959` (`+0.0581`) and `sale_week_calendar` `0.1908`.
    - **Precision@50:** `0.2606` `[0.1868, 0.3335]` vs. `calendar_age` `0.1394` (**nearly 2x**).
    - **Brier:** `0.0833` (best of all models; base rate `0.0901`).
    - **Lead time:** `3.0w` median (IQR `3.0–4.0w`), `11.3%` of true onsets flagged `>= 2w` ahead vs. `5.6%` (`calendar_age`).
- **Untouched Holdout (`2020-06-01`–`2020-08-17`, touched once; excludes December sale, base rate `0.1240`):**
  - `lightgbm` retained the best **Brier score (`0.1032`)**, **but trailed the calendar baselines on PR-AUC (`0.1805` vs. `0.2413` `calendar_age`) and Precision@50 (`0.0933` vs. `0.1817` `sale_week_calendar`)**.
  - **Key diagnostic finding (reported without re-tuning):** The holdout's 4-week calibration slice landed inside the April 2020 COVID-19 lockdown trough, compressing calibrated holdout probabilities to `<= 0.18` so the fixed validation probability threshold triggered `0` flags on holdout (`Med Lead = 0.0w`).

---

## 3. Interview Talking Points from Phase 2

- **"Why did you use `gap = N + 1` instead of `gap = N`?"**
  - Because `y_4w(f, t)` checks for onsets up to `t + 4`, and confirming an onset at `t + 4` requires `PI(f, t + 5) <= 0.90`. Purging `N + 1 = 5` weeks (and dropping the final 5 right-censored weeks) guarantees zero persistence leakage across train/test boundaries, verified by `test_splits.py`.
- **"Why did LightGBM beat every baseline on rolling validation (`+0.058` PR-AUC) but underperform calendar baselines on the June–August 2020 holdout?"**
  - Two concrete, real-world reasons: (1) June is the single largest annual clearance wave in H&M's calendar, where seasonal lookup is strongest, and (2) our chronological 4-week calibration slice before June 2020 landed right in the April 2020 COVID lockdown trough, compressing isotonic probabilities to `<= 0.18` and breaking the static probability cutoff. That directly justifies **top-K capacity ranking** in the product watchlist (Phase 4) and **PSI/KS drift-triggered recalibration** (Phase 7).
