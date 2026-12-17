# ADR-0013: Calendar-as-Offset (`init_score`) LightGBM Experiment (Post-Hoc)

Status: Accepted (Post-hoc, holdout previously consumed)

## Context
Because market-adjusted markdown onsets still cluster around mid-June and mid-December clearance windows, we tested whether training LightGBM with `calendar_age` log-odds passed as `init_score` (so trees learn *only* the residual saturation lift beyond seasonality) outperforms standard LightGBM on rolling validation folds.

## Decision
**Retain standard LightGBM (with pooled OOF sigmoid calibration per ADR-0011) as the production model**, and keep `CalendarOffsetLgbmModel` as a diagnostic benchmark.

Measured validation-only results (4 folds, `2019-10-21`–`2020-05-25`, paired week-block bootstrap 95% CIs):
- `calendar_offset` vs. `calendar_age`:
  - `PR-AUC`: `0.2528` vs. `0.1959` → **`+0.0569`** `[+0.0304, +0.0883]`
  - `P@50`: `0.2588` vs. `0.1394` → **`+0.1194`** `[+0.0600, +0.1763]`
  - `Flagged >= 2w (top-K=50)`: `4.0%` vs. `1.6%` → **`+2.36pp`** `[+1.14pp, +4.09pp]`
- `calendar_offset` vs. `lightgbm_raw`:
  - `PR-AUC`: `0.2528` vs. `0.2759` → **`-0.0230`** `[-0.0329, -0.0135]` (significantly worse)
  - `P@50`: `0.2588` vs. `0.2737` → **`-0.0150`** `[-0.0391, +0.0119]`
  - `ECE`: `0.0114` (best calibration of all models), `Brier`: `0.0829` (vs. `0.0817` `lightgbm_raw`).

## Alternatives Considered
- **Adopting `CalendarOffsetLgbmModel` in production:** Attractive because its raw `ECE` (`0.0114`) is excellent and it explicitly separates seasonal prior from residual saturation trees, but it sacrifices `-0.0230` validation PR-AUC (95% CI strictly negative) because fixing the calendar offset prevents trees from learning non-linear interactions between seasonality and saturation features (e.g., variant flooding matters more 4 weeks before summer clearance than in February).

## Consequences
- **Positive:** The experiment rigorously proves that saturation/velocity/price features add **`+0.0569` PR-AUC** and **`+0.1194` P@50** strictly *on top of* the `calendar_age` prior, refuting the concern that LightGBM merely memorized the calendar.
- **Negative:** Standard LightGBM requires SHAP explanations to communicate both calendar and saturation drivers clearly to planners.
