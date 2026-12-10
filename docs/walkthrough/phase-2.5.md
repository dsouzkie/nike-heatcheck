# Phase 2.5 Walkthrough: Evaluation Hardening (Post-Hoc, Holdout Spent)

This walkthrough explains how Phase 2.5 audited and hardened our Phase 2 evaluation methodology strictly on the 4 rolling validation folds—without ever re-tuning or re-selecting on the spent final holdout (`2020-06-01`–`2020-08-17`).

---

## 1. What Phase 2.5 Diagnosed & Fixed

1. **Root Cause of v1 Holdout Failure (Tie Analysis — Task 1)**
   - Read-only inspection of the v1 holdout artifact (`45,742` rows) proved that raw LightGBM produced **`45,742` distinct scores (`tied_at_max = 1`, max `0.7929`)**, whereas v1 isotonic calibration fitted on a single 4-week COVID-trough slice collapsed predictions into `150` distinct values with **`29,004` rows (63.4% of the holdout) tied at the maximum `0.1778`**.
   - Ranking on isotonic output made `Precision@50` and `PR-AUC` arbitrary across a 29k-row tie block, while the static validation probability cutoff emitted `0` flags.

2. **Dual-Score Contract, Pooled OOF Calibration & Top-K Flagging (Tasks 2, 3, 6 → ADR-0011)**
   - Separated **ranking (`raw_score`)** from **probability calibration (`calibrated_prob`)**.
   - Replaced the fragile 4-week calibration slice with **pooled internal temporal out-of-fold (OOF) calibration** across the full purged training window (`PooledOofCalibratedLgbm`), improving validation Brier (`0.0833` → `0.0817`), ECE (`0.0236` → `0.0174` for OOF sigmoid), `PR-AUC` (`0.2540` → `0.2783`), and `P@50` (`0.2606` → `0.2881`) with zero tie blocks.
   - Standardized the production flagging rule to **top-K per week by `raw_score`** (default `K = 50`, matched capacity across all models), replacing `0.0w` with `N/A` on 0 catches and reporting Detection Rate separately.
   - Locked the Phase 3/4 contract in [ADR-0011](../adr/0011-raw-vs-calibrated-scoring-and-top-k-flagging.md): `/score` returns `raw_score`, `calibrated_prob`, weekly `rank`, and `model_version`; `weekly_scores` persists all four columns.

3. **Shock-Weighting Audit (Task 4)**
   - Added a unit test (`test_shock_weights_assign_025_and_reach_lgbm_fit`) verifying weights of `0.25` are assigned to `2020-03-02`–`2020-04-27` and passed into `LGBMClassifier.fit`.
   - Per-fold audit proved why v1 weighted vs. unweighted were identical: v1's `core_train` ended `2019-12-23` (`0` shock rows in all 4 folds). Under pooled OOF training (`oof_train` ending `2020-03-02`), `4,149` shock rows enter `fold_4`, moving `fold_4` PR-AUC from `0.3081` to `0.3085` (negligible).

4. **Paired Week-Block Bootstrap CIs & Per-Fold Lift (Tasks 5, 8)**
   - Paired resampling across identical weeks confirmed `lightgbm_raw` beats both `calendar_age` (`+0.0799` PR-AUC `[+0.0540, +0.1109]`, `+0.1344` P@50 `[+0.0703, +0.1910]`, `+2.29pp` flagged `>=2w` `[+0.96pp, +3.76pp]`) and `sale_week_calendar` (`+0.0851` PR-AUC `[+0.0614, +0.1163]`).
   - Per-fold lift (`P@50 / base_rate`) made regime decay transparent: `2.29x` (`fold_1`), `5.06x` (`fold_2`), `2.90x` (`fold_3`), `1.57x` (`fold_4`, COVID regime vs. `0.95x` for `calendar_age`).

5. **Calendar-as-Offset Experiment & Bootstrap-Derived CI Gate (Task 7 → ADR-0012, ADR-0013)**
   - Training LightGBM with `calendar_age` log-odds as `init_score` beat `calendar_age` by `+0.0569` PR-AUC `[+0.0304, +0.0883]` (proving real residual saturation lift), while standard LightGBM outperformed it by `+0.0230` PR-AUC by learning seasonality × saturation interactions ([ADR-0013](../adr/0013-calendar-offset-init-score-experiment.md)).
   - Upgraded `metrics/baseline.json` to **v2** with tolerances derived from `0.5 × 95% bootstrap half-width` (~1 SE) per [ADR-0012](../adr/0012-bootstrap-derived-ci-regression-tolerances.md).

---

## 2. Interview Talking Points from Phase 2.5

- **"Why should you never rank on isotonic-calibrated probabilities?"**
  - Isotonic regression is a piecewise-constant step function. Fitted on a small or shifted calibration slice, it creates massive tie blocks (we observed 29,004 rows—63.4% of our holdout—tied at `0.1778`), destroying top-K ranking. Always rank on `raw_score` and use `calibrated_prob` strictly for probability estimation and Brier/ECE monitoring.
- **"Why didn't you re-evaluate your improved Phase 2.5 model on the June–August 2020 holdout?"**
  - Once you inspect holdout errors and change calibration or flagging logic in response, the holdout is **spent**—re-reporting improved holdout numbers would be post-hoc test-set leakage. We keep the v1 holdout verdict frozen and validate all hardening changes strictly on rolling validation folds with paired week-block bootstrap CIs.
