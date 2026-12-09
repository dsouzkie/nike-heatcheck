# HeatCheck — Model & Agent Evaluation Report

Status: **v1 (Phase 2 Measured Results)**  
Label Spec: [docs/label-spec.md](label-spec.md) (`y_4w`, `0.85 / 0.90`, `>= 8` weeks history, final `N + 1 = 5` weeks right-censored)  
Backtest Protocol: [ADR-0010](adr/0010-backtest-protocol-and-ci-gates.md)

---

## 1. Pre-Committed Evaluation Criteria & Honest Verdict

- **Verdict (Honest Assessment):**
  - **Rolling validation (4 folds):** **Meets all pre-committed criteria** (`+0.0581` PR-AUC, `+0.1212` Precision@50, `+5.72pp` onsets flagged `>= 2w` ahead vs. strongest calendar baseline `calendar_age`, winning on all 4 folds and all 4 stratified slices).
  - **Untouched holdout (`2020-06-01`–`2020-08-17`, touched once):** **Does NOT beat the calendar baselines** on PR-AUC (`0.1805` vs. `0.2413` `calendar_age` and `0.2364` `sale_week_calendar`) or Precision@50 (`0.0933` vs. `0.1817`), though LightGBM retains the best Brier score (`0.1032` vs. `0.1053`).
  - **Root-cause failure analysis (not re-tuned on holdout):** (1) The holdout's dedicated 4-week calibration slice fell directly inside the April 2020 COVID-19 lockdown trough, where isotonic calibration compressed predicted probabilities to `<= 0.18`, causing the fixed validation probability threshold to emit `0` flags on holdout (`Med Lead = 0.0w`). In production, weekly triage should rank by **top-K per week** (capacity-based) rather than a static probability cutoff, paired with drift-triggered recalibration (Phase 7). (2) Mid-June 2020 is the single largest annual summer clearance peak in the dataset, where calendar lookup naturally dominates.
- **Primary capacity `K`:** `K = 50` families/week (pre-committed in v0 before training; median weekly eligible = `3,929`, median weekly positives = `322.5`).
- **Holdout scope caveat:** Final 12 uncensored weeks span `2020-06-01` to `2020-08-17` (summer 2020; **excludes the December winter sale**).

---

## 2. Rolling-Origin Validation Results (4 Folds, `gap = 5` Weeks, Dedicated 4w Calibration Slice)

Base-rate reference (random classifier): **PR-AUC = `0.1001`**, **Brier = `0.0901`**.

### 2.1 Aggregate Across Validation Folds (95% Week-Block Bootstrap CIs)

| Model | PR-AUC [95% CI] | P@50 [95% CI] | Brier [95% CI] | Med Lead (IQR) | Flagged >=2w | False Alarms/wk |
|---|---:|---:|---:|---:|---:|---:|
| `velocity_drop` | 0.1136 [0.0872, 0.1462] | 0.1113 [0.0806, 0.1413] | 0.0901 [0.0732, 0.1112] | 4.0w (3.0–4.0) | 1.6% | 46.3 |
| `calendar_age` | 0.1959 [0.1384, 0.2284] | 0.1394 [0.1000, 0.1838] | 0.0858 [0.0692, 0.1065] | 3.0w (2.0–4.0) | 5.6% | 37.2 |
| `sale_week_calendar` | 0.1908 [0.1314, 0.2207] | 0.1200 [0.0862, 0.1591] | 0.0867 [0.0699, 0.1074] | 3.0w (3.0–3.0) | 6.1% | 38.0 |
| `logistic_regression` | 0.1218 [0.0873, 0.1737] | 0.1206 [0.0875, 0.1619] | 0.0928 [0.0754, 0.1143] | 2.0w (2.0–4.0) | 0.8% | 48.2 |
| `lightgbm` | 0.2540 [0.1974, 0.2969] | 0.2606 [0.1868, 0.3335] | 0.0833 [0.0674, 0.1033] | 3.0w (3.0–4.0) | 11.3% | 45.8 |

### 2.2 Multi-Capacity Precision@K & Recall@K (Validation Folds)

| Model | P@20 / R@20 | P@50 / R@50 | P@100 / R@100 | P@200 / R@200 |
|---|---:|---:|---:|---:|
| `velocity_drop` | 0.119 / 0.008 | 0.111 / 0.019 | 0.107 / 0.034 | 0.109 / 0.067 |
| `calendar_age` | 0.136 / 0.006 | 0.139 / 0.017 | 0.136 / 0.032 | 0.134 / 0.066 |
| `sale_week_calendar` | 0.095 / 0.005 | 0.120 / 0.016 | 0.112 / 0.028 | 0.119 / 0.064 |
| `logistic_regression` | 0.083 / 0.007 | 0.121 / 0.021 | 0.135 / 0.047 | 0.140 / 0.096 |
| `lightgbm` | 0.248 / 0.017 | 0.261 / 0.043 | 0.248 / 0.076 | 0.225 / 0.130 |

### 2.3 Per-Fold Breakdown (PR-AUC / Precision@50)

| Fold | Eval Window | Base Rate | `velocity_drop` | `calendar_age` | `sale_week_calendar` | `logistic_regression` | `lightgbm` |
|---|---|---:|---:|---:|---:|---:|---:|
| `fold_1` | `2019-10-21`–`2019-12-09` | 0.130 | 0.115 / 0.135 | 0.225 / 0.217 | 0.200 / 0.145 | 0.098 / 0.133 | 0.294 / 0.298 |
| `fold_2` | `2019-12-16`–`2020-02-03` | 0.086 | 0.112 / 0.123 | 0.128 / 0.148 | 0.132 / 0.175 | 0.163 / 0.190 | 0.230 / 0.417 |
| `fold_3` | `2020-02-10`–`2020-03-30` | 0.056 | 0.059 / 0.028 | 0.121 / 0.073 | 0.126 / 0.060 | 0.071 / 0.077 | 0.160 / 0.155 |
| `fold_4` | `2020-04-06`–`2020-05-25` | 0.126 | 0.147 / 0.160 | 0.233 / 0.120 | 0.239 / 0.100 | 0.188 / 0.083 | 0.301 / 0.172 |

---

## 3. Stratified Slices & ADR-0009 Shock-Weighting Ablation (Validation Folds)

| Slice | Rows | Base Rate | `calendar_age` PR-AUC | `sale_week_calendar` PR-AUC | `lightgbm` PR-AUC | `lightgbm` P@50 |
|---|---:|---:|---:|---:|---:|---:|
| `pre_covid` | 71,086 | 0.109 | 0.1797 | 0.1755 | 0.2491 | 0.3495 |
| `covid_regime` | 46,747 | 0.087 | 0.2207 | 0.2262 | 0.2824 | 0.1308 |
| `recent_launch_8_25w` | 44,339 | 0.142 | 0.2421 | 0.2377 | 0.2974 | 0.2744 |
| `established_26w_plus` | 73,494 | 0.075 | 0.1561 | 0.1545 | 0.2139 | 0.1950 |

- **ADR-0009 Shock-Weighting Ablation (0.25x weight on `2020-03-02`–`2020-04-27` in training folds only):** PR-AUC = `0.2540` (vs. unweighted `0.2540`), Brier = `0.0833` (vs. unweighted `0.0833`).

---

## 4. Untouched Final Holdout (`2020-06-01` to `2020-08-17` — Touched Once)

Base-rate reference: **PR-AUC = `0.1240`**, **Brier = `0.1086`**. Note: excludes the December winter sale.

| Model | PR-AUC [95% CI] | P@50 [95% CI] | Brier [95% CI] | Med Lead (IQR) | Flagged >=2w | False Alarms/wk |
|---|---:|---:|---:|---:|---:|---:|
| `velocity_drop` | 0.1118 [0.0705, 0.1692] | 0.0817 [0.0533, 0.1125] | 0.1090 [0.0681, 0.1506] | 0.0w (0.0–0.0) | 0.0% | 0.0 |
| `calendar_age` | 0.2413 [0.1410, 0.2836] | 0.1367 [0.1000, 0.1925] | 0.1053 [0.0707, 0.1384] | 2.0w (1.0–3.0) | 20.0% | 284.1 |
| `sale_week_calendar` | 0.2364 [0.1380, 0.2911] | 0.1817 [0.1058, 0.2583] | 0.1064 [0.0707, 0.1414] | 2.0w (2.0–3.0) | 20.1% | 266.3 |
| `logistic_regression` | 0.1484 [0.1229, 0.1895] | 0.1483 [0.1167, 0.1810] | 0.1090 [0.0681, 0.1516] | 1.5w (1.2–1.8) | 0.0% | 1.4 |
| `lightgbm` | 0.1805 [0.1212, 0.2433] | 0.0933 [0.0741, 0.1167] | 0.1032 [0.0648, 0.1403] | 0.0w (0.0–0.0) | 0.0% | 0.0 |

### Diagnostic Figures

![PR Curves](figures/phase-2/pr_curves.png)

![Calibration Curve](figures/phase-2/calibration_curve.png)

![Lead Time Distribution](figures/phase-2/lead_time_dist.png)

### Sample SHAP Explanations (Top 3 Flagged Holdout Families — Explicit `log-odds` Units)

- **Family `0924137` (`2020-08-17`, risk `0.18`):** Online sales share: 69% (+0.48 log-odds); Family age (weeks): 9 (+0.36 log-odds); Weeks to season end: 18 (-0.32 log-odds)
- **Family `0270382` (`2020-06-01`, risk `0.18`):** Weeks to season end: 3 (+0.85 log-odds); Family age (weeks): 89 (-0.28 log-odds); Market-adjusted price index: 0.80x (+0.25 log-odds)
- **Family `0270381` (`2020-06-01`, risk `0.18`):** Weeks to season end: 3 (+0.91 log-odds); Family age (weeks): 89 (-0.27 log-odds); Calendar seasonality (cos): -0.94 (+0.23 log-odds)

---

## 5. Agent Evaluation (Phase 5)

*`TBD (measure in Phase 5)`*
