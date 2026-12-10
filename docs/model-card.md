# HeatCheck — Model Card (`lgbm-oof-sigmoid-v2`)

## 1. Model Details

- **Model Version:** `lgbm-oof-sigmoid-v2`
- **Model Type:** LightGBM binary classifier (`lightgbm.Booster`, native text artifact `model.txt`) paired with a pooled internal temporal out-of-fold (OOF) Platt/sigmoid probability calibrator (`metadata.json`).
- **Task:** Predict whether a product family (`product_code`) will experience a **market-adjusted markdown onset** (`price_index <= 0.85` followed by `price_index <= 0.90`, `>= 8` weeks history, `>= 5` weekly units) within the next **$N = 4$ weeks** ([docs/label-spec.md](label-spec.md)).
- **Training Window & Cutoff (ADR-0015):**
  - `train_start = 2018-11-12`, `train_end = 2020-04-20`, `data_cutoff = 2020-05-25` (`299,662` eligible rows).
  - Every training row's full label + 2-week persistence window (`week_start + 5 weeks`) ends on or before `2020-05-25`, strictly before the spent holdout (`2020-06-01`–`2020-08-17`, `holdout_status = "spent_excluded_from_training"`).

> **Important Distinction (Exported Model vs. Backtest Fold Models):**  
> The exported serving model (`lgbm-oof-sigmoid-v2`) is **NOT** identical to the 4 expanding rolling-origin fold models evaluated in `metrics/baseline.json` (`validation_v2_posthoc`) or the v1 holdout model (`holdout_v1_frozen`). Those backtest models were trained on earlier expanding windows (`fold_1`..`fold_4` ending `2019-09-16` through `2020-03-02`) to measure out-of-sample generalization. The exported model retrains the same architecture and validation-tuned hyperparameters on all eligible rows whose label windows complete on or before `2020-05-25`.

---

## 2. Intended Use & Out-of-Scope Uses

- **Intended use:** Weekly merchandising triage—ranking eligible product families by `raw_score` to surface the top-`K` (`K = 50` default) families for planner review, paired with calibrated onset probabilities (`calibrated_prob`), SHAP `log-odds` reasons, and `[p1, p99]`-bounded sensitivity simulations.
- **Out-of-scope uses:**
  - Automated pricing or inventory markdown execution without human planner review.
  - Causal demand elasticity or causal "what-if" inference (`/whatif` is strictly model sensitivity analysis).
  - Commercial deployment on proprietary Nike data (validated solely on public H&M academic/non-commercial data).

---

## 3. Evaluation Summary (Rolling Validation & Spent v1 Holdout)

See [docs/evaluation-report.md](evaluation-report.md) for full tables, paired 95% bootstrap CIs, and failure analysis:
- **Rolling Validation (4 folds, `2019-10-21`–`2020-05-25`, base rate `0.1001`, post-hoc OOF sigmoid):**
  - `PR-AUC`: `0.2783` `[0.2273, 0.3188]` (paired gain over `calendar_age` for `lightgbm_raw`: `+0.0799 [+0.0540, +0.1109]`).
  - `Precision@50`: `0.2881` `[0.2118, 0.3641]` (lift `2.29x`, `5.06x`, `2.90x`, `1.57x` across folds 1–4).
  - `Brier`: `0.0817` `[0.0661, 0.1010]` | `ECE`: `0.0174`.
  - Top-`K=50` triage: `3.0w` median lead time, `5.5%` detection rate (`4.0%` flagged `>= 2w` ahead). Most onsets (~94.5%) are not flagged at `K = 50` against `322.5` median weekly positives.
- **Spent v1 Holdout (`2020-06-01`–`2020-08-17`, frozen verbatim):**
  - v1 isotonic calibration tied `29,004 / 45,742` rows at `0.1778`, causing v1 holdout `P@50` (`0.0933`) and `PR-AUC` (`0.1805`) to trail `calendar_age` (`0.2413`), while retaining best Brier (`0.1032`). Holdout is spent and not re-run for tuning/selection.

---

## 4. Known Limitations & Ethical Considerations

- **No inventory or funnel data:** Oversupply is inferred from purchase velocity, variant count, and price movement.
- **Seasonality & regime sensitivity:** Validation folds contain no summer clearance period; lift decays from `3.32x` (`pre_covid`) to `1.68x` (`covid_regime`).
- **Privacy:** `customer_id` is pre-hashed in H&M and aggregated into family-week ratios; no individual customer identifiers are stored or exposed.
