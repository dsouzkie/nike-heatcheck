# HeatCheck — Model & Agent Evaluation Report

Status: **v0 (Pre-Committed Criteria — Committed Before Any Model Runs)**  
Label Spec: [docs/label-spec.md](label-spec.md) (`y_4w`, `0.85 / 0.90`, `>= 8` weeks history, final `N + 1 = 5` weeks right-censored)  
Backtest Protocol: [ADR-0010](adr/0010-backtest-protocol-and-ci-gates.md)

---

## 1. Pre-Committed Evaluation Criteria (Locked Before Training)

### Dataset Scale (Measured in Phase 1)
- Active uncensored eligible weeks ($N = 4$): **93 weeks** (`2018-11-12` to `2020-08-17` after dropping the final $N + 1 = 5$ right-censored weeks).
- Median eligible families per week: **`3,929`** (range `2,872` – `5,501`).
- Median positive families (`y_4w = 1`) per week: **`322.5`** (IQR `152` – `652`).

### Primary Capacity `K` & Multi-Capacity Reporting
- **Pre-committed primary `K`:** **`K = 50`** families reviewed per week (~1.3% of the median weekly eligible catalog; realistic weekly triage capacity for a small merchandising team).
- **Additional capacities reported:** `K ∈ {20, 50, 100, 200}` for both **Precision@K** and **Recall@K** (mean across evaluation weeks).

### Metrics (Rare-Event Protocol — No Accuracy)
1. **PR-AUC** (Average Precision) with 95% week-block bootstrap CI and **base-rate reference** (random classifier `PR-AUC = positive_rate`).
2. **Precision@K** and **Recall@K** for `K ∈ {20, 50, 100, 200}` (mean across weeks, with 95% week-block bootstrap CI for primary `K = 50`).
3. **First Flag & Lead Time:**
   - Choose the operating score threshold $\tau$ strictly on **rolling validation folds** such that the mean number of flagged families per week matches primary capacity `K = 50`.
   - For each true onset `(family_id, w_onset)` occurring in an evaluation window, define **first flag** as the earliest eligible week $t \in [w_{\text{onset}} - 4\text{w},\; w_{\text{onset}} - 1\text{w}]$ where $\text{score}(f, t) \ge \tau$.
   - **Lead time** = $(w_{\text{onset}} - t) / 7 \in \{1, 2, 3, 4\}$ weeks (conditional on caught onsets).
   - Report **median lead time**, **IQR**, and **% of all true onsets flagged $\ge 2$ weeks ahead** (unconditional across all true onsets, including misses).
4. **Weekly False-Alarm Rate:** Mean number (and share) of flagged families per week with `y_4w = 0` at threshold $\tau$.
5. **Calibration:** **Brier score** (with 95% bootstrap CI and base-rate reference $p(1-p)$) and reliability curve, evaluated strictly out-of-sample using the dedicated calibration slice (ADR-0010).

### What Counts as "Better" (Pre-Committed Decision Rule)
- LightGBM is considered meaningfully better than the baselines only if, on the **rolling validation folds** (and confirmed on the untouched holdout), it:
  1. Beats the **strongest calendar baseline** (`sale-week-aware calendar` or `calendar + family-age`) by at least **`+0.02` PR-AUC** (with non-overlapping or clearly positive bootstrap delta), **AND**
  2. Matches or improves **Precision@50** and **% of onsets flagged $\ge 2$ weeks ahead** at matched weekly capacity.
- If LightGBM only matches or loses to the seasonal baseline, we will report that honestly and evaluate what SHAP adds in explainability.

### Holdout Caveat
- The final **12 uncensored eligible weeks** are held out untouched and evaluated **once**. Because the dataset ends on `2020-09-21` and the final `5` weeks are right-censored, the holdout spans **late May to mid-August 2020** (covering the June summer sale and post-sale tail, and **excluding the December winter sale**).

---

## 2. Rolling-Origin Validation Results (4 Folds, `gap = 5` Weeks)

*`TBD (measure in Phase 2)`*

### 2.1 Aggregate Across Validation Folds (with 95% Bootstrap CIs)

*`TBD (measure in Phase 2)`*

### 2.2 Per-Fold Breakdown

*`TBD (measure in Phase 2)`*

---

## 3. Stratified Evaluation Slices

- **Pre-COVID (`week_start < 2020-03-01`) vs. COVID regime (`week_start >= 2020-03-01`):** `TBD (measure in Phase 2)`
- **Recently launched (`8 <= weeks_since_first_sale < 26`) vs. Established (`>= 26` weeks):** `TBD (measure in Phase 2)`
- **ADR-0009 training-fold shock-weighting ablation:** `TBD (measure in Phase 2)`

---

## 4. Untouched Final Holdout (Last 12 Uncensored Weeks — Touched Once)

*`TBD (measure in Phase 2)`*

---

## 5. Agent Evaluation (Phase 5)

*`TBD (measure in Phase 5)`*
