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

4. **Real H&M Label Validation (`pipelines/src/heatcheck_ml/validate_labels.py` → [docs/label-validation.md](../label-validation.md))**
   - Generated real-data figures and sensitivity metrics:
     - `1,210,518` total family-weeks; `334,258` eligible `N=4` rows; `40,551` detected onsets.
     - Positive rate at primary `0.85 / 0.90` thresholds: `8.92%` (`N=2`), `17.81%` (`N=4`), `25.66%` (`N=6`), shifting smoothly across `0.80/0.85` (`15.24%` for `N=4`) and `0.90/0.95` (`21.81%` for `N=4`).
     - Peak onset weeks align directly with real retail clearance calendars: mid-June summer sales (`2020-06-15`: 2,658; `2019-06-17`: 2,130), mid-December winter sales (`2018-12-17`: 2,086; `2019-12-16`: 1,905), and Black Friday (`2019-11-25`: 1,113).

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
