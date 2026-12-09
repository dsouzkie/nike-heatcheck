# Phase 1 Walkthrough: Labels & Features

This walkthrough explains how HeatCheck turns 31.79M raw H&M transactions into leakage-free weekly labels and features, and how to walk through the methodology in an interview.

---

## 1. What Was Built

1. **ADR-0008 ([0008-label-definition-and-thresholds.md](../adr/0008-label-definition-and-thresholds.md))**
   - Formalized the like-for-like price index `PI(f, w)`, 2-week persistence thresholds (`0.85 / 0.90`), 4-week onset cooldown, eligibility filters (`>= 8` weeks history, `>= 5` weekly units, not already in markdown), right-censoring for the final $N$ weeks, and the anti-leakage `peer_markdown_rate` rule.

2. **Markdown-Onset Label Pipeline (`pipelines/src/heatcheck_ml/labels.py`)**
   - Built tests-first (`pipelines/tests/test_labels.py`) on synthetic fixtures covering colorway-mix shifts, single-week price dips, sustained markdown onsets, cooldown suppression, eligibility, and right-censoring.
   - Executed on the full 31,788,324-row H&M Parquet lake in DuckDB (`data/features/family_week_labels.parquet`).

3. **Point-in-Time Feature Pipeline & Automated Leakage Tests (`pipelines/src/heatcheck_ml/features.py`)**
   - Implemented all 29 Section 5.4 features across four groups:
     - *Saturation & demand:* `units_w`, `units_4w`, `units_8w`, `velocity_ratio`, `velocity_decay` (OLS log-units slope over 6 weeks), `weeks_since_first_sale`, `weeks_since_peak`, `share_of_lifetime_sales_so_far`, `new_buyer_ratio`, `repeat_buyer_ratio`, `new_buyer_ratio_change_4w`, `active_variants`, `variant_growth_4w`, `top_variant_share` (HHI), `variant_new_count`.
     - *Price:* `price_dispersion_4w`, `pi_w`, `pi_lag_1`, `pi_lag_2`, `pi_lag_4`, `min_pi_4w`, `peer_markdown_rate`.
     - *Channel & customer:* `online_share`, `online_share_change_4w`, `avg_customer_age`, `buyer_count_4w`.
     - *Calendar:* `week_of_year_sin`, `week_of_year_cos`, `weeks_to_season_end`.
   - Verified with `pipelines/tests/test_leakage.py`: for sampled `(family_id, week_start)` rows, transactions are truncated strictly at `t_dat <= week_end(t)` and every single feature column is asserted equal to the full-dataset feature table.

4. **Real H&M Label Validation (`pipelines/src/heatcheck_ml/validate_labels.py` → [docs/label-validation.md](../label-validation.md), frozen in [docs/label-spec.md](../label-spec.md))**
   - After Phase 1 review, we amended ADR-0008 and added [ADR-0009](../adr/0009-covid-shock-handling.md) to: (a) compute `ref_price` at the `(article_id, sales_channel_id, week_start)` grain so online/store price differences cannot fake markdowns, (b) gate `raw_price_index` on `units_w >= 5` and enforce `>= 8` weeks minimum history directly on markdown/onset labels, and (c) divide by the global weekly `market_price_index` (`rel_pi = raw_pi / market_pi`) to define **market-adjusted onsets** (earlier or deeper than the market-wide sale).
   - Measured impact on the 31.79M-row H&M dataset:
     - `1,210,518` total family-weeks; `367,910` eligible `N=4` rows; `16,936` market-adjusted onsets (down 58% from `40,551` raw unadjusted onsets).
     - Positive rate at primary `0.85 / 0.90` thresholds: `5.68%` (`N=2`), `11.14%` (`N=4`), `15.87%` (`N=6`), shifting smoothly across `0.80/0.85` (`9.48%` for `N=4`) and `0.90/0.95` (`13.30%` for `N=4`).
     - Black Friday (`2019-11-25`) dropped out of the top-5 peak weeks across all three thresholds, while `2020-03-02` (early COVID demand shock; handled per ADR-0009) surfaced at #5 for `0.80/0.85` and `0.85/0.90`.

5. **DVC Pipeline Stages (`pipelines/dvc.yaml`)**
   - Added `labels`, `features`, and `validate_labels` stages downstream of `ingest`.

---

## 2. Interview Talking Points from Phase 1

- **"How did you define markdown without a discount flag?"**
  - Like-for-like sales-weighted price index `PI(f, w)` comparing each variant's weekly median price against its own trailing 8-week median (excluding week `w`). This prevents colorway-mix shifts from looking like price cuts. Requiring 2-week persistence (`<= 0.85` then `<= 0.90`) rejects 1-week promo noise.
- **"How did you catch and prevent temporal leakage?"**
  - Subtle example: `peer_markdown_rate` could easily leak week `t+1` if it reused the label's `PI(w+1) <= 0.90` definition. Instead, we defined point-in-time peer confirmation using `(t-1, t)` and enforced zero lookahead with an automated truncation test (`test_leakage.py`) that recomputes every feature from `t_dat <= week_end(t)` and asserts exact equality.
- **"Why do the validation plots show sharp June and December spikes?"**
  - Fashion retail clears seasonal inventory in mid-June and mid-December (plus Black Friday). That strong seasonality is exactly why Phase 2 benchmarks LightGBM against a seasonal-age baseline so we measure real incremental signal rather than just memorizing the calendar.
