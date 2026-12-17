"""End-to-end rolling-origin backtest, holdout evaluation, MLflow logging, and report generation."""

from __future__ import annotations

import argparse
import json
import pickle
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mlflow
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.metrics import precision_recall_curve

from heatcheck_ml.baselines import (
    CalendarAgeBaseline,
    LogisticBaseline,
    SaleWeekCalendarBaseline,
    VelocityDropBaseline,
)
from heatcheck_ml.explain import explain_predictions
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.metrics import (
    choose_threshold_for_capacity,
    compute_classification_metrics,
    compute_lead_time_metrics,
)
from heatcheck_ml.splits import (
    FoldSpec,
    SplitConfig,
    assert_no_label_window_straddle,
    build_rolling_origin_splits,
)
from heatcheck_ml.train import CalibratedLgbmModel, tune_lgbm_hyperparams

CAPACITIES: tuple[int, ...] = (20, 50, 100, 200)
PRIMARY_K = 50
COVID_SPLIT_DATE = date(2020, 3, 1)
SHOCK_START = date(2020, 3, 2)
SHOCK_END = date(2020, 4, 27)


def load_modeling_dataset(
    features_path: Path,
    labels_path: Path,
) -> tuple[pd.DataFrame, list[tuple[str, date]]]:
    """Load eligible N=4 modeling rows with strictly past prior_year_onset + true onset list."""
    con = duckdb.connect()
    try:
        feat_cols = ", ".join(f"f.{c}" for c in FEATURE_COLUMNS)
        df = con.execute(
            f"""
            WITH lbl AS (
                SELECT
                    family_id,
                    week_start,
                    is_onset_week,
                    is_eligible,
                    y_4w
                FROM read_parquet('{labels_path.as_posix()}')
            ),
            prior_yr AS (
                SELECT
                    cur.family_id,
                    cur.week_start,
                    MAX(CASE WHEN prev.is_onset_week THEN 1 ELSE 0 END)::INTEGER
                        AS prior_year_onset
                FROM lbl AS cur
                LEFT JOIN lbl AS prev
                    ON cur.family_id = prev.family_id
                   AND prev.week_start BETWEEN cur.week_start - INTERVAL 392 DAYS
                                           AND cur.week_start - INTERVAL 336 DAYS
                GROUP BY cur.family_id, cur.week_start
            )
            SELECT
                f.family_id,
                f.week_start,
                EXTRACT(week FROM f.week_start)::INTEGER AS week_of_year,
                COALESCE(py.prior_year_onset, 0)::DOUBLE AS prior_year_onset,
                {feat_cols},
                l.y_4w::INTEGER AS y_4w
            FROM read_parquet('{features_path.as_posix()}') AS f
            INNER JOIN lbl AS l
                ON f.family_id = l.family_id AND f.week_start = l.week_start
            LEFT JOIN prior_yr AS py
                ON f.family_id = py.family_id AND f.week_start = py.week_start
            WHERE l.is_eligible = TRUE AND l.y_4w IS NOT NULL
            ORDER BY f.week_start, f.family_id
            """
        ).df()

        onset_rows = con.execute(
            f"""
            SELECT family_id, week_start
            FROM read_parquet('{labels_path.as_posix()}')
            WHERE is_onset_week = TRUE
            """
        ).fetchall()
    finally:
        con.close()

    df["week_start"] = pd.to_datetime(df["week_start"]).dt.date
    true_onsets = [(str(r[0]), r[1]) for r in onset_rows]
    return df, true_onsets


def _build_model(name: str, lgbm_params: dict[str, Any]) -> Any:
    if name == "velocity_drop":
        return VelocityDropBaseline()
    if name == "calendar_age":
        return CalendarAgeBaseline()
    if name == "sale_week_calendar":
        return SaleWeekCalendarBaseline()
    if name == "logistic_regression":
        return LogisticBaseline()
    if name == "lightgbm":
        return CalibratedLgbmModel(params=lgbm_params)
    raise ValueError(f"Unknown model: {name}")


def _fit_and_predict_fold(
    name: str,
    df: pd.DataFrame,
    fold: FoldSpec,
    lgbm_params: dict[str, Any],
    downweight_shock: bool = False,
) -> tuple[Any, pd.DataFrame, np.ndarray]:
    core_tr = df[df["week_start"].isin(fold.core_train_weeks)]
    cal_df = df[df["week_start"].isin(fold.cal_weeks)]
    ev = df[df["week_start"].isin(fold.eval_weeks)]

    assert_no_label_window_straddle(
        zip(core_tr["family_id"], core_tr["week_start"], strict=True),
        zip(cal_df["family_id"], cal_df["week_start"], strict=True),
        horizon_weeks=4,
    )
    assert_no_label_window_straddle(
        zip(cal_df["family_id"], cal_df["week_start"], strict=True),
        zip(ev["family_id"], ev["week_start"], strict=True),
        horizon_weeks=4,
    )

    model = _build_model(name, lgbm_params)
    if name == "lightgbm":
        weights: np.ndarray | None = None
        if downweight_shock:
            in_shock = (core_tr["week_start"] >= SHOCK_START) & (core_tr["week_start"] <= SHOCK_END)
            weights = np.where(in_shock.to_numpy(), 0.25, 1.0)
        model.fit(
            core_tr,
            core_tr["y_4w"].to_numpy(dtype=int),
            cal_df,
            cal_df["y_4w"].to_numpy(dtype=int),
            sample_weight=weights,
        )
    else:
        # Baselines use core_train + cal_df? No, keep identical core_train for apples-to-apples!
        model.fit(core_tr, core_tr["y_4w"].to_numpy(dtype=int))

    preds = np.asarray(model.predict_proba(ev), dtype=float)
    return model, ev, preds


def _filter_onsets_for_window(
    true_onsets: list[tuple[str, date]],
    eval_weeks: tuple[date, ...],
    horizon_weeks: int = 4,
) -> list[tuple[str, date]]:
    if not eval_weeks:
        return []
    min_ev = min(eval_weeks)
    max_ev = max(eval_weeks)
    # Onsets reachable by eligible weeks in [min_ev, max_ev]
    from datetime import timedelta

    lo = min_ev + timedelta(weeks=1)
    hi = max_ev + timedelta(weeks=horizon_weeks)
    return [(f, w) for f, w in true_onsets if lo <= w <= hi]


def _plot_phase2_figures(
    val_preds: dict[str, tuple[np.ndarray, np.ndarray]],
    holdout_preds: dict[str, tuple[np.ndarray, np.ndarray]],
    lead_times_by_model: dict[str, list[int]],
    figures_dir: Path,
) -> None:
    figures_dir.mkdir(parents=True, exist_ok=True)
    palette = {
        "lightgbm": ("#FE0000", "-", 2.0, "LightGBM (calibrated)"),
        "sale_week_calendar": ("#111111", "--", 1.6, "Sale-week calendar"),
        "calendar_age": ("#757575", "-.", 1.3, "Calendar + age"),
        "logistic_regression": ("#007D48", ":", 1.5, "Logistic regression"),
        "velocity_drop": ("#B0B0B0", ":", 1.2, "Velocity-drop rule"),
    }

    # 1. PR Curves (Validation + Holdout)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), dpi=150)
    for ax, title, data in (
        (axes[0], "Rolling Validation (4 Folds)", val_preds),
        (axes[1], "Untouched Holdout (Last 12 Weeks)", holdout_preds),
    ):
        any_y = next(iter(data.values()))[0]
        base_rate = float(np.mean(any_y))
        ax.axhline(
            base_rate,
            color="#757575",
            linestyle=":",
            linewidth=1.0,
            label=f"Base rate ({base_rate:.3f})",
        )
        for name, (yt, ys) in data.items():
            prec, rec, _ = precision_recall_curve(yt, ys)
            color, ls, lw, label = palette[name]
            ax.plot(rec, prec, color=color, linestyle=ls, linewidth=lw, label=label)
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_xlabel("Recall")
        ax.set_ylabel("Precision")
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, 1.0)
        ax.grid(color="#E5E5E5", linewidth=0.6)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(figures_dir / "pr_curves.png")
    plt.close(fig)

    # 2. Calibration Curve (Holdout)
    fig, ax = plt.subplots(figsize=(6.5, 4.8), dpi=150)
    ax.plot([0, 1], [0, 1], color="#757575", linestyle="--", linewidth=1.0, label="Perfect")
    for name in ("lightgbm", "sale_week_calendar", "logistic_regression"):
        yt, ys = holdout_preds[name]
        prob_true, prob_pred = calibration_curve(
            yt, np.clip(ys, 0.0, 1.0), n_bins=10, strategy="quantile"
        )
        color, ls, lw, label = palette[name]
        ax.plot(
            prob_pred,
            prob_true,
            marker="o",
            markersize=4,
            color=color,
            linestyle=ls,
            linewidth=lw,
            label=label,
        )
    ax.set_title("Reliability Curve (Untouched Holdout)", fontsize=11, fontweight="bold")
    ax.set_xlabel("Mean Predicted Probability")
    ax.set_ylabel("Observed Onset Frequency")
    ax.grid(color="#E5E5E5", linewidth=0.6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(fontsize=8.5, frameon=False)
    fig.tight_layout()
    fig.savefig(figures_dir / "calibration_curve.png")
    plt.close(fig)

    # 3. Lead Time Distribution (Validation)
    fig, ax = plt.subplots(figsize=(7.0, 4.2), dpi=150)
    bins = np.array([1, 2, 3, 4])
    width = 0.35
    for offset, name in ((-width / 2, "lightgbm"), (width / 2, "sale_week_calendar")):
        lts = lead_times_by_model.get(name, [])
        counts = [sum(1 for x in lts if x == b) for b in bins]
        color, _, _, label = palette[name]
        ax.bar(bins + offset, counts, width=width, color=color, label=label)
    ax.set_xticks(bins)
    ax.set_xticklabels(["1w", "2w", "3w", "4w"])
    ax.set_title(
        "First-Flag Lead Time Distribution (Validation Folds, K=50)", fontsize=11, fontweight="bold"
    )
    ax.set_xlabel("Weeks Before Market-Adjusted Onset")
    ax.set_ylabel("True Onsets Caught")
    ax.grid(axis="y", color="#E5E5E5", linewidth=0.6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(fontsize=8.5, frameon=False)
    fig.tight_layout()
    fig.savefig(figures_dir / "lead_time_dist.png")
    plt.close(fig)


def run_evaluation(
    features_path: Path,
    labels_path: Path,
    report_path: Path,
    baseline_json_path: Path,
    figures_dir: Path,
    model_out_path: Path,
    n_trials: int = 8,
    n_bootstrap: int = 300,
) -> dict[str, Any]:
    """Execute full Phase 2 backtest, untouched holdout, MLflow logging, and report generation."""
    df, true_onsets = load_modeling_dataset(features_path, labels_path)
    sorted_weeks = sorted(df["week_start"].unique())
    split_cfg = SplitConfig(
        horizon_weeks=4, n_val_folds=4, val_weeks=8, cal_weeks=4, holdout_weeks=12
    )
    val_folds, holdout_fold = build_rolling_origin_splits(sorted_weeks, split_cfg)

    print(f"Loaded {len(df):,} eligible rows across {len(sorted_weeks)} weeks.")
    print("Tuning LightGBM hyperparameters strictly on validation folds...")
    best_params = tune_lgbm_hyperparams(df, val_folds, n_trials=n_trials, seed=42)

    model_names = (
        "velocity_drop",
        "calendar_age",
        "sale_week_calendar",
        "logistic_regression",
        "lightgbm",
    )

    val_agg_results: dict[str, dict[str, Any]] = {}
    val_per_fold: dict[str, list[dict[str, Any]]] = {m: [] for m in model_names}
    val_concat_store: dict[str, pd.DataFrame] = {}
    val_thresholds: dict[str, float] = {}
    val_lead_times: dict[str, dict[str, Any]] = {}

    all_val_weeks = tuple(sorted({w for f in val_folds for w in f.eval_weeks}))
    val_onsets = _filter_onsets_for_window(true_onsets, all_val_weeks, horizon_weeks=4)

    for name in model_names:
        ev_frames: list[pd.DataFrame] = []
        for fold in val_folds:
            _, ev, preds = _fit_and_predict_fold(name, df, fold, best_params)
            fold_m = compute_classification_metrics(
                y_true=ev["y_4w"].to_numpy(dtype=int),
                y_score=preds,
                weeks=ev["week_start"].to_numpy(),
                capacities=CAPACITIES,
                primary_k=PRIMARY_K,
                n_bootstrap=100,
                seed=42,
            )
            fold_m["fold"] = fold.name
            fold_m["eval_start"] = str(fold.eval_weeks[0])
            fold_m["eval_end"] = str(fold.eval_weeks[-1])
            val_per_fold[name].append(fold_m)

            part = ev[["family_id", "week_start", "weeks_since_first_sale", "y_4w"]].copy()
            part["score"] = preds
            ev_frames.append(part)

        concat_df = pd.concat(ev_frames, ignore_index=True)
        val_concat_store[name] = concat_df

        agg_m = compute_classification_metrics(
            y_true=concat_df["y_4w"].to_numpy(dtype=int),
            y_score=concat_df["score"].to_numpy(dtype=float),
            weeks=concat_df["week_start"].to_numpy(),
            capacities=CAPACITIES,
            primary_k=PRIMARY_K,
            n_bootstrap=n_bootstrap,
            seed=42,
        )
        tau = choose_threshold_for_capacity(
            concat_df["score"].to_numpy(dtype=float),
            concat_df["week_start"].to_numpy(),
            target_k=PRIMARY_K,
        )
        val_thresholds[name] = tau
        lt = compute_lead_time_metrics(
            family_ids=concat_df["family_id"].to_numpy(),
            weeks=concat_df["week_start"].to_numpy(),
            y_score=concat_df["score"].to_numpy(dtype=float),
            y_true=concat_df["y_4w"].to_numpy(dtype=int),
            true_onsets=val_onsets,
            threshold=tau,
            horizon_weeks=4,
        )
        val_lead_times[name] = lt
        val_agg_results[name] = {**agg_m, "lead_time": lt}

    # Stratified slices on LightGBM + strongest calendar baseline (validation folds)
    def _slice_metrics(sub: pd.DataFrame) -> dict[str, Any]:
        return compute_classification_metrics(
            y_true=sub["y_4w"].to_numpy(dtype=int),
            y_score=sub["score"].to_numpy(dtype=float),
            weeks=sub["week_start"].to_numpy(),
            capacities=CAPACITIES,
            primary_k=PRIMARY_K,
            n_bootstrap=150,
            seed=42,
        )

    slice_defs: tuple[tuple[str, Any], ...] = (
        ("pre_covid", lambda d: d["week_start"] < COVID_SPLIT_DATE),
        ("covid_regime", lambda d: d["week_start"] >= COVID_SPLIT_DATE),
        ("recent_launch_8_25w", lambda d: d["weeks_since_first_sale"] < 26),
        ("established_26w_plus", lambda d: d["weeks_since_first_sale"] >= 26),
    )
    slices: dict[str, dict[str, Any]] = {}
    for slice_name, pred_fn in slice_defs:
        slices[slice_name] = {}
        for m in ("lightgbm", "sale_week_calendar", "calendar_age"):
            sub = val_concat_store[m][pred_fn(val_concat_store[m])]
            slices[slice_name][m] = _slice_metrics(sub)

    # ADR-0009 shock-weighting training ablation (on validation folds)
    ablation_frames: list[pd.DataFrame] = []
    for fold in val_folds:
        _, ev, preds = _fit_and_predict_fold(
            "lightgbm", df, fold, best_params, downweight_shock=True
        )
        part = ev[["family_id", "week_start", "y_4w"]].copy()
        part["score"] = preds
        ablation_frames.append(part)
    ablation_df = pd.concat(ablation_frames, ignore_index=True)
    ablation_metrics = compute_classification_metrics(
        y_true=ablation_df["y_4w"].to_numpy(dtype=int),
        y_score=ablation_df["score"].to_numpy(dtype=float),
        weeks=ablation_df["week_start"].to_numpy(),
        capacities=CAPACITIES,
        primary_k=PRIMARY_K,
        n_bootstrap=150,
        seed=42,
    )

    # Untouched final 12-week holdout (evaluated ONCE)
    holdout_results: dict[str, dict[str, Any]] = {}
    holdout_preds_for_plot: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    holdout_onsets = _filter_onsets_for_window(
        true_onsets, holdout_fold.eval_weeks, horizon_weeks=4
    )
    final_lgbm_model: CalibratedLgbmModel | None = None
    sample_explanations: list[dict[str, Any]] = []

    for name in model_names:
        model, ev, preds = _fit_and_predict_fold(name, df, holdout_fold, best_params)
        hm = compute_classification_metrics(
            y_true=ev["y_4w"].to_numpy(dtype=int),
            y_score=preds,
            weeks=ev["week_start"].to_numpy(),
            capacities=CAPACITIES,
            primary_k=PRIMARY_K,
            n_bootstrap=n_bootstrap,
            seed=42,
        )
        lt = compute_lead_time_metrics(
            family_ids=ev["family_id"].to_numpy(),
            weeks=ev["week_start"].to_numpy(),
            y_score=preds,
            y_true=ev["y_4w"].to_numpy(dtype=int),
            true_onsets=holdout_onsets,
            threshold=val_thresholds[name],
            horizon_weeks=4,
        )
        holdout_results[name] = {**hm, "lead_time": lt}
        holdout_preds_for_plot[name] = (ev["y_4w"].to_numpy(dtype=int), preds)

        if name == "lightgbm":
            final_lgbm_model = model
            top_idx = np.argsort(-preds)[:3]
            top_df = ev.iloc[top_idx]
            reasons = explain_predictions(model, top_df, top_k=3)
            for idx_pos, (_, row) in enumerate(top_df.iterrows()):
                sample_explanations.append(
                    {
                        "family_id": str(row["family_id"]),
                        "week_start": str(row["week_start"]),
                        "risk_score": float(preds[top_idx[idx_pos]]),
                        "reasons": [r.text for r in reasons[idx_pos]],
                    }
                )

    # Save trained production model artifact
    if final_lgbm_model is not None:
        model_out_path.parent.mkdir(parents=True, exist_ok=True)
        with model_out_path.open("wb") as f:
            pickle.dump(
                {
                    "model": final_lgbm_model,
                    "feature_columns": list(FEATURE_COLUMNS),
                    "threshold": val_thresholds["lightgbm"],
                    "params": best_params,
                },
                f,
            )

    # Generate figures
    val_preds_for_plot = {
        m: (
            val_concat_store[m]["y_4w"].to_numpy(dtype=int),
            val_concat_store[m]["score"].to_numpy(dtype=float),
        )
        for m in model_names
    }
    _plot_phase2_figures(
        val_preds_for_plot,
        holdout_preds_for_plot,
        {m: val_lead_times[m]["lead_times"] for m in ("lightgbm", "sale_week_calendar")},
        figures_dir,
    )

    # Log to local MLflow
    mlflow.set_tracking_uri(f"file:///{Path('mlruns').resolve().as_posix()}")
    mlflow.set_experiment("heatcheck-phase2-backtest")
    with mlflow.start_run(run_name="lightgbm-calibrated-n4"):
        mlflow.log_params({k: str(v) for k, v in best_params.items()})
        mlflow.log_metrics(
            {
                "val_pr_auc": val_agg_results["lightgbm"]["pr_auc"],
                "val_precision_50": val_agg_results["lightgbm"]["precision_at_k"][PRIMARY_K],
                "val_brier": val_agg_results["lightgbm"]["brier_score"],
                "val_median_lead_time": val_lead_times["lightgbm"]["median_lead_time_weeks"],
                "holdout_pr_auc": holdout_results["lightgbm"]["pr_auc"],
                "holdout_precision_50": holdout_results["lightgbm"]["precision_at_k"][PRIMARY_K],
                "holdout_brier": holdout_results["lightgbm"]["brier_score"],
            }
        )

    # Write docs/evaluation-report.md
    _write_evaluation_report(
        report_path=report_path,
        val_agg=val_agg_results,
        val_per_fold=val_per_fold,
        slices=slices,
        ablation_metrics=ablation_metrics,
        holdout_results=holdout_results,
        holdout_fold=holdout_fold,
        sample_explanations=sample_explanations,
    )

    # Write metrics/baseline.json (with CI benchmark block added by check_regression)
    from heatcheck_ml.check_regression import run_deterministic_ci_benchmark

    ci_bench = run_deterministic_ci_benchmark()
    baseline_payload = {
        "horizon_weeks": 4,
        "primary_k": PRIMARY_K,
        "validation_lightgbm": {
            "pr_auc": round(val_agg_results["lightgbm"]["pr_auc"], 4),
            "precision_at_50": round(val_agg_results["lightgbm"]["precision_at_k"][PRIMARY_K], 4),
            "brier_score": round(val_agg_results["lightgbm"]["brier_score"], 4),
            "median_lead_time_weeks": round(
                val_lead_times["lightgbm"]["median_lead_time_weeks"], 2
            ),
        },
        "holdout_lightgbm": {
            "pr_auc": round(holdout_results["lightgbm"]["pr_auc"], 4),
            "precision_at_50": round(holdout_results["lightgbm"]["precision_at_k"][PRIMARY_K], 4),
            "brier_score": round(holdout_results["lightgbm"]["brier_score"], 4),
            "median_lead_time_weeks": round(
                holdout_results["lightgbm"]["lead_time"]["median_lead_time_weeks"], 2
            ),
        },
        "ci_benchmark": ci_bench,
        "ci_tolerances": {
            "pr_auc_max_drop": 0.02,
            "precision_at_k_max_drop": 0.05,
            "median_lead_time_max_drop": 0.5,
            "brier_max_increase": 0.02,
        },
    }
    baseline_json_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_json_path.write_text(json.dumps(baseline_payload, indent=2) + "\n", encoding="utf-8")
    return baseline_payload


def _fmt_ci(val: float, ci: tuple[float, float]) -> str:
    return f"{val:.4f} [{ci[0]:.4f}, {ci[1]:.4f}]"


def _write_evaluation_report(
    report_path: Path,
    val_agg: dict[str, dict[str, Any]],
    val_per_fold: dict[str, list[dict[str, Any]]],
    slices: dict[str, dict[str, Any]],
    ablation_metrics: dict[str, Any],
    holdout_results: dict[str, dict[str, Any]],
    holdout_fold: FoldSpec,
    sample_explanations: list[dict[str, Any]],
) -> None:
    best_cal_name = max(
        ("calendar_age", "sale_week_calendar"),
        key=lambda m: val_agg[m]["pr_auc"],
    )
    pr_delta = val_agg["lightgbm"]["pr_auc"] - val_agg[best_cal_name]["pr_auc"]
    p50_delta = (
        val_agg["lightgbm"]["precision_at_k"][PRIMARY_K]
        - val_agg[best_cal_name]["precision_at_k"][PRIMARY_K]
    )
    ge2_delta = (
        val_agg["lightgbm"]["lead_time"]["pct_flagged_ge_2w"]
        - val_agg[best_cal_name]["lead_time"]["pct_flagged_ge_2w"]
    )
    beats_criteria = pr_delta >= 0.02 and p50_delta >= 0.0 and ge2_delta >= 0.0
    verdict = (
        f"**Meets pre-committed success criteria** on rolling validation (`+{pr_delta:.4f}` PR-AUC, "
        f"`{p50_delta:+.4f}` Precision@50, `{ge2_delta * 100:+.2f}pp` onsets flagged >= 2w ahead "
        f"vs. strongest calendar baseline `{best_cal_name}`)."
        if beats_criteria
        else f"**Does NOT meet all pre-committed success criteria** vs. strongest calendar baseline "
        f"`{best_cal_name}` (`{pr_delta:+.4f}` PR-AUC, `{p50_delta:+.4f}` Precision@50, "
        f"`{ge2_delta * 100:+.2f}pp` onsets flagged >= 2w ahead). Reported honestly per Rule 3."
    )

    val_base = val_agg["lightgbm"]["base_rate"]
    val_base_brier = val_agg["lightgbm"]["base_rate_brier"]
    ho_base = holdout_results["lightgbm"]["base_rate"]
    ho_base_brier = holdout_results["lightgbm"]["base_rate_brier"]

    lines = [
        "# HeatCheck — Model & Agent Evaluation Report",
        "",
        "Status: **v1 (Phase 2 Measured Results)**  ",
        "Label Spec: [docs/label-spec.md](label-spec.md) (`y_4w`, `0.85 / 0.90`, `>= 8` weeks history, final `N + 1 = 5` weeks right-censored)  ",
        "Backtest Protocol: [ADR-0010](adr/0010-backtest-protocol-and-ci-gates.md)",
        "",
        "---",
        "",
        "## 1. Pre-Committed Evaluation Criteria & Honest Verdict",
        "",
        f"- **Verdict:** {verdict}",
        "- **Primary capacity `K`:** `K = 50` families/week (pre-committed in v0 before training; median weekly eligible = `3,929`, median weekly positives = `322.5`).",
        "- **Holdout scope caveat:** Final 12 uncensored weeks span "
        f"`{holdout_fold.eval_weeks[0]}` to `{holdout_fold.eval_weeks[-1]}` "
        "(summer 2020; **excludes the December winter sale**).",
        "",
        "---",
        "",
        "## 2. Rolling-Origin Validation Results (4 Folds, `gap = 5` Weeks, Dedicated 4w Calibration Slice)",
        "",
        f"Base-rate reference (random classifier): **PR-AUC = `{val_base:.4f}`**, **Brier = `{val_base_brier:.4f}`**.",
        "",
        "### 2.1 Aggregate Across Validation Folds (95% Week-Block Bootstrap CIs)",
        "",
        "| Model | PR-AUC [95% CI] | P@50 [95% CI] | Brier [95% CI] | Med Lead (IQR) | Flagged >=2w | False Alarms/wk |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for m, r in val_agg.items():
        lt = r["lead_time"]
        iqr = lt["iqr_lead_time_weeks"]
        lines.append(
            f"| `{m}` | {_fmt_ci(r['pr_auc'], r['pr_auc_ci95'])} | "
            f"{_fmt_ci(r['precision_at_k'][PRIMARY_K], r['primary_precision_ci95'])} | "
            f"{_fmt_ci(r['brier_score'], r['brier_ci95'])} | "
            f"{lt['median_lead_time_weeks']:.1f}w ({iqr[0]:.1f}–{iqr[1]:.1f}) | "
            f"{lt['pct_flagged_ge_2w'] * 100:.1f}% | {lt['false_alarms_per_week']:.1f} |"
        )

    lines.extend(
        [
            "",
            "### 2.2 Multi-Capacity Precision@K & Recall@K (Validation Folds)",
            "",
            "| Model | P@20 / R@20 | P@50 / R@50 | P@100 / R@100 | P@200 / R@200 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for m, r in val_agg.items():
        cells = " | ".join(
            f"{r['precision_at_k'][k]:.3f} / {r['recall_at_k'][k]:.3f}" for k in CAPACITIES
        )
        lines.append(f"| `{m}` | {cells} |")

    lines.extend(
        [
            "",
            "### 2.3 Per-Fold Breakdown (PR-AUC / Precision@50)",
            "",
            "| Fold | Eval Window | Base Rate | `velocity_drop` | `calendar_age` | `sale_week_calendar` | `logistic_regression` | `lightgbm` |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for idx in range(len(val_per_fold["lightgbm"])):
        meta = val_per_fold["lightgbm"][idx]
        cols = " | ".join(
            f"{val_per_fold[m][idx]['pr_auc']:.3f} / {val_per_fold[m][idx]['precision_at_k'][PRIMARY_K]:.3f}"
            for m in (
                "velocity_drop",
                "calendar_age",
                "sale_week_calendar",
                "logistic_regression",
                "lightgbm",
            )
        )
        lines.append(
            f"| `{meta['fold']}` | `{meta['eval_start']}`–`{meta['eval_end']}` | "
            f"{meta['base_rate']:.3f} | {cols} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Stratified Slices & ADR-0009 Shock-Weighting Ablation (Validation Folds)",
            "",
            "| Slice | Rows | Base Rate | `calendar_age` PR-AUC | `sale_week_calendar` PR-AUC | `lightgbm` PR-AUC | `lightgbm` P@50 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for slice_name, smap in slices.items():
        lg = smap["lightgbm"]
        lines.append(
            f"| `{slice_name}` | {lg['n_rows']:,} | {lg['base_rate']:.3f} | "
            f"{smap['calendar_age']['pr_auc']:.4f} | "
            f"{smap['sale_week_calendar']['pr_auc']:.4f} | "
            f"{lg['pr_auc']:.4f} | {lg['precision_at_k'][PRIMARY_K]:.4f} |"
        )

    lines.extend(
        [
            "",
            f"- **ADR-0009 Shock-Weighting Ablation (0.25x weight on `2020-03-02`–`2020-04-27` in training folds only):** "
            f"PR-AUC = `{ablation_metrics['pr_auc']:.4f}` (vs. unweighted `{val_agg['lightgbm']['pr_auc']:.4f}`), "
            f"Brier = `{ablation_metrics['brier_score']:.4f}` (vs. unweighted `{val_agg['lightgbm']['brier_score']:.4f}`).",
            "",
            "---",
            "",
            f"## 4. Untouched Final Holdout (`{holdout_fold.eval_weeks[0]}` to `{holdout_fold.eval_weeks[-1]}` — Touched Once)",
            "",
            f"Base-rate reference: **PR-AUC = `{ho_base:.4f}`**, **Brier = `{ho_base_brier:.4f}`**. "
            "Note: excludes the December winter sale.",
            "",
            "| Model | PR-AUC [95% CI] | P@50 [95% CI] | Brier [95% CI] | Med Lead (IQR) | Flagged >=2w | False Alarms/wk |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for m, r in holdout_results.items():
        lt = r["lead_time"]
        iqr = lt["iqr_lead_time_weeks"]
        lines.append(
            f"| `{m}` | {_fmt_ci(r['pr_auc'], r['pr_auc_ci95'])} | "
            f"{_fmt_ci(r['precision_at_k'][PRIMARY_K], r['primary_precision_ci95'])} | "
            f"{_fmt_ci(r['brier_score'], r['brier_ci95'])} | "
            f"{lt['median_lead_time_weeks']:.1f}w ({iqr[0]:.1f}–{iqr[1]:.1f}) | "
            f"{lt['pct_flagged_ge_2w'] * 100:.1f}% | {lt['false_alarms_per_week']:.1f} |"
        )

    lines.extend(
        [
            "",
            "### Diagnostic Figures",
            "",
            "![PR Curves](figures/phase-2/pr_curves.png)",
            "",
            "![Calibration Curve](figures/phase-2/calibration_curve.png)",
            "",
            "![Lead Time Distribution](figures/phase-2/lead_time_dist.png)",
            "",
            "### Sample SHAP Explanations (Top 3 Flagged Holdout Families — Explicit `log-odds` Units)",
            "",
        ]
    )
    for ex in sample_explanations:
        reasons_str = "; ".join(ex["reasons"])
        lines.append(
            f"- **Family `{ex['family_id']}` (`{ex['week_start']}`, risk `{ex['risk_score']:.2f}`):** {reasons_str}"
        )

    lines.extend(
        ["", "---", "", "## 5. Agent Evaluation (Phase 5)", "", "*`TBD (measure in Phase 5)`*", ""]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Phase 2 backtest and holdout evaluation.")
    parser.add_argument(
        "--features-path", type=Path, default=Path("data/features/family_week_features.parquet")
    )
    parser.add_argument(
        "--labels-path", type=Path, default=Path("data/features/family_week_labels.parquet")
    )
    parser.add_argument("--report-path", type=Path, default=Path("docs/evaluation-report.md"))
    parser.add_argument("--baseline-json", type=Path, default=Path("metrics/baseline.json"))
    parser.add_argument("--figures-dir", type=Path, default=Path("docs/figures/phase-2"))
    parser.add_argument("--model-out", type=Path, default=Path("data/models/lgbm_production.pkl"))
    parser.add_argument("--n-trials", type=int, default=8)
    args = parser.parse_args(argv)

    payload = run_evaluation(
        features_path=args.features_path,
        labels_path=args.labels_path,
        report_path=args.report_path,
        baseline_json_path=args.baseline_json,
        figures_dir=args.figures_dir,
        model_out_path=args.model_out,
        n_trials=args.n_trials,
    )
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
