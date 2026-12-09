# ADR-0005: LightGBM and MLflow for Tabular Markdown-Onset Modeling

Status: Accepted

## Context
Predicting markdown onset within $N$ weeks from weekly aggregated product-family features (velocity ratios, variant counts, price dispersion, peer markdown rates, calendar seasonality) is a structured tabular binary classification problem with class imbalance and non-linear feature interactions. Planners also require fast, faithful, per-prediction explanations.

## Decision
- Use **LightGBM** as the primary model family, evaluated honestly against three baselines (velocity-drop rule, seasonal-age rule, logistic regression).
- Use **SHAP `TreeExplainer`** for exact, fast per-family feature attributions converted into deterministic templated reasons.
- Use **MLflow** for experiment tracking (parameters, per-fold metrics, artifacts) and model registry (`staging` / `production` stages).

## Alternatives Considered
- **XGBoost / CatBoost:** Strong tabular alternatives; LightGBM is faster on CPU for rolling-origin backtesting and integrates cleanly with SHAP `TreeExplainer`.
- **Deep learning (TFT / tabular neural nets):** Higher compute and tuning overhead, weaker interpretability, and rarely superior on ~2 years of weekly tabular retail data.

## Consequences
- **Positive:** Fast CPU training and sub-150ms single-family scoring + SHAP explanation; reproducible experiment lineage in MLflow.
- **Negative:** Tree models do not extrapolate smoothly outside the training feature range, so the what-if simulator must reject out-of-range edits and label outputs as model sensitivity, not causal effect.
- **Follow-ups:** Validate calibration (Brier score / reliability curve) and commit `metrics/baseline.json` in Phase 2.
