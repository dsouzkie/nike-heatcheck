# ADR-0009: Handling the 2020-03-02 COVID-19 Demand Shock in Backtesting & Drift Monitoring

Status: Accepted (Validated in Phase 2)

## Context
Phase 1 label validation on the H&M dataset (`2018-09-20` to `2020-09-22`) identified a sharp spike in market-adjusted onsets starting the week of **`2020-03-02`**, coinciding with the initial COVID-19 demand shock and European retail store closures. Because the dataset spans only two years, this shock sits near the boundary between training/validation folds and the final holdout window (~last 12 weeks, mid-June to September 2020).

If left unexamined, this regime shift creates two risks:
1. **Training distortion:** Training on an extreme macro shock can shift model calibration or feature weights (e.g., `online_share_change_4w` spiking abruptly due to store closures rather than normal franchise saturation).
2. **Evaluation ambiguity:** Aggregate backtest metrics can hide whether the model works in normal retail regimes versus macro shocks.

## Decision (Proposed)
1. **Preserve the raw and curated data intact:** Never silently delete March–May 2020 from `data/curated/` or from the final untouched holdout. Real production models encounter macro shocks, and cherry-picking history would violate our honesty contract.
2. **Stratified evaluation reporting in Phase 2 (`docs/evaluation-report.md`):**
   - Report rolling-origin backtest metrics (`PR-AUC`, `precision@20`, median lead time, Brier score) **overall** AND **stratified by regime**:
     - *Pre-shock folds:* `week_start < 2020-03-01`
     - *Shock / post-shock folds:* `week_start >= 2020-03-01`
   - Run an explicit sensitivity check in Phase 2 comparing (a) unweighted training on all prior weeks vs. (b) down-weighting or excluding the peak shock window (`2020-03-02` through `2020-04-27`) **from training folds only** (never from validation or holdout). Adopt down-weighting only if it improves out-of-sample validation PR-AUC / calibration without hurting shock-period recall.
3. **Reuse `2020-03-02` as a real-world drift benchmark in Phase 7:**
   - Validate that our weekly PSI/KS feature-drift and score-drift monitors (`online_share`, `velocity_ratio`, score distribution) fire on the March 2020 regime shift.

## Alternatives Considered
- **Hard-dropping March–May 2020 from the dataset:** Rejected; artificially inflates metrics and hides regime-shift behavior.
- **Adding an `is_covid_shock` binary indicator feature:** Rejected; macro shocks are not known $N$ weeks in advance in production, and a calendar-specific dummy cannot generalize.

## Consequences
- **Positive:** Transparent, interview-ready handling of a real macro regime shift; separates normal franchise-saturation performance from shock performance; provides an authentic drift-alert test case for Phase 7.
- **Negative:** Requires two extra reporting slices and one training-weight ablation in Phase 2.
- **Follow-ups:** Phase 2 measured the training-fold shock-weighting ablation (`PR-AUC 0.2540` vs. unweighted `0.2540`, `Brier 0.0833` vs. `0.0833`—because the 4 validation folds had `gap = 5` before `2020-05-25`, the March–April shock barely entered training folds) and uncovered a critical real-world calibration-slice finding: the holdout's 4-week calibration slice landed in the April 2020 lockdown trough, compressing holdout probabilities to `<= 0.18`. This directly motivates top-K capacity ranking and Phase 7 drift-triggered recalibration.
