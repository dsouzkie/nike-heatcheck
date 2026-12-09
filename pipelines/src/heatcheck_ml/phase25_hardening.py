"""Phase 2.5 evaluation hardening diagnostics (validation-only; holdout is spent)."""

from __future__ import annotations

import json
import pickle
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from heatcheck_ml.baselines import (
    CalendarAgeBaseline,
    LogisticBaseline,
    SaleWeekCalendarBaseline,
    VelocityDropBaseline,
)
from heatcheck_ml.evaluate import CAPACITIES, COVID_SPLIT_DATE, PRIMARY_K, load_modeling_dataset
from heatcheck_ml.metrics import (
    choose_threshold_for_capacity,
    compute_classification_metrics,
    compute_ece,
    compute_lead_time_metrics,
    compute_lead_time_top_k,
    compute_paired_bootstrap_diff,
    compute_tie_stats,
)
from heatcheck_ml.splits import (
    SplitConfig,
    assert_no_label_window_straddle,
    build_rolling_origin_splits,
)
from heatcheck_ml.train import (
    CalibratedLgbmModel,
    CalendarOffsetLgbmModel,
    PooledOofCalibratedLgbm,
    compute_shock_sample_weights,
)


def _filter_onsets(
    true_onsets: list[tuple[str, date]], eval_weeks: tuple[date, ...], horizon_weeks: int = 4
) -> list[tuple[str, date]]:
    lo = min(eval_weeks) + timedelta(weeks=1)
    hi = max(eval_weeks) + timedelta(weeks=horizon_weeks)
    return [(f, w) for f, w in true_onsets if lo <= w <= hi]


def run_phase25_diagnostics(
    features_path: Path = Path("data/features/family_week_features.parquet"),
    labels_path: Path = Path("data/features/family_week_labels.parquet"),
    v1_model_path: Path = Path("data/models/lgbm_production.pkl"),
    out_json: Path = Path("data/features/phase25_diagnostics.json"),
) -> dict[str, Any]:
    """Run all 8 Phase 2.5 diagnostics strictly on validation folds (+ read-only v1 holdout ties)."""
    df, true_onsets = load_modeling_dataset(features_path, labels_path)
    sorted_weeks = sorted(df["week_start"].unique())
    split_cfg = SplitConfig(
        horizon_weeks=4, n_val_folds=4, val_weeks=8, cal_weeks=4, holdout_weeks=12
    )
    val_folds, holdout_fold = build_rolling_origin_splits(sorted_weeks, split_cfg)

    with v1_model_path.open("rb") as f:
        v1_bundle = pickle.load(f)
    v1_params: dict[str, Any] = v1_bundle["params"]
    v1_holdout_model: CalibratedLgbmModel = v1_bundle["model"]

    # Task 1 (read-only on spent holdout using existing v1 artifact)
    ho_df = df[df["week_start"].isin(holdout_fold.eval_weeks)]
    v1_ho_raw = v1_holdout_model.predict_raw_proba(ho_df)
    v1_ho_cal = v1_holdout_model.predict_proba(ho_df)
    holdout_v1_ties = {
        "lightgbm_v1_raw": compute_tie_stats(v1_ho_raw),
        "lightgbm_v1_calibrated": compute_tie_stats(v1_ho_cal),
        "v1_calibrator_kind": v1_holdout_model._calibrator_kind,
    }

    # Validation folds (ALL new work stays strictly on val_folds)
    all_val_weeks = tuple(sorted({w for f in val_folds for w in f.eval_weeks}))
    val_onsets = _filter_onsets(true_onsets, all_val_weeks, horizon_weeks=4)

    tie_table: dict[str, list[dict[str, Any]]] = {
        m: []
        for m in (
            "velocity_drop",
            "calendar_age",
            "sale_week_calendar",
            "logistic_regression",
            "lightgbm_v1_cal",
            "lightgbm_raw",
            "lightgbm_oof_sigmoid",
            "lightgbm_oof_iso_smooth",
            "lightgbm_calendar_offset",
        )
    }

    val_store: dict[str, list[pd.DataFrame]] = {k: [] for k in tie_table}
    shock_audit: list[dict[str, Any]] = []
    per_fold_lift: list[dict[str, Any]] = []

    for fold in val_folds:
        core_tr = df[df["week_start"].isin(fold.core_train_weeks)]
        cal_df = df[df["week_start"].isin(fold.cal_weeks)]
        # Full purged training window for OOF models: all weeks <= eval_start - gap (5 weeks)
        oof_train_cutoff = fold.eval_weeks[0] - timedelta(weeks=split_cfg.gap_weeks)
        oof_tr = df[df["week_start"] <= oof_train_cutoff]
        ev = df[df["week_start"].isin(fold.eval_weeks)]

        assert_no_label_window_straddle(
            zip(oof_tr["family_id"], oof_tr["week_start"], strict=True),
            zip(ev["family_id"], ev["week_start"], strict=True),
            horizon_weeks=4,
        )

        y_core = core_tr["y_4w"].to_numpy(dtype=int)
        y_cal = cal_df["y_4w"].to_numpy(dtype=int)
        y_oof_tr = oof_tr["y_4w"].to_numpy(dtype=int)
        y_ev = ev["y_4w"].to_numpy(dtype=int)

        # Baselines on core_tr (matching v1)
        preds_fold: dict[str, np.ndarray] = {}
        for bname, bcls in (
            ("velocity_drop", VelocityDropBaseline),
            ("calendar_age", CalendarAgeBaseline),
            ("sale_week_calendar", SaleWeekCalendarBaseline),
            ("logistic_regression", LogisticBaseline),
        ):
            bm = bcls()
            bm.fit(core_tr, y_core)
            preds_fold[bname] = bm.predict_proba(ev)

        # v1 LightGBM (dedicated 4w cal slice) -> record BOTH raw and calibrated
        v1_m = CalibratedLgbmModel(params=v1_params)
        v1_m.fit(core_tr, y_core, cal_df, y_cal)
        preds_fold["lightgbm_raw"] = v1_m.predict_raw_proba(ev)
        preds_fold["lightgbm_v1_cal"] = v1_m.predict_proba(ev)

        # Task 3: Pooled OOF calibration (sigmoid vs smoothed isotonic) on purged oof_tr
        oof_sig = PooledOofCalibratedLgbm(params=v1_params, method="sigmoid", n_oof_folds=4)
        oof_sig.fit(oof_tr, y_oof_tr)
        preds_fold["lightgbm_oof_sigmoid"] = oof_sig.predict_proba(ev)

        oof_iso = PooledOofCalibratedLgbm(
            params=v1_params, method="isotonic_smoothed", n_oof_folds=4
        )
        oof_iso.fit(oof_tr, y_oof_tr)
        preds_fold["lightgbm_oof_iso_smooth"] = oof_iso.predict_proba(ev)

        # Task 7: Calendar-as-offset LightGBM (init_score = logit(calendar_age)) on core_tr
        off_m = CalendarOffsetLgbmModel(params=v1_params)
        off_m.fit(core_tr, y_core)
        preds_fold["lightgbm_calendar_offset"] = off_m.predict_raw_proba(ev)

        # Task 4: Shock-weighting audit (check both core_tr and oof_tr!)
        w_core = compute_shock_sample_weights(core_tr["week_start"])
        n_shock_core = int(np.sum(w_core < 1.0))
        w_oof = compute_shock_sample_weights(oof_tr["week_start"])
        n_shock_oof = int(np.sum(w_oof < 1.0))

        m_oof_unw = PooledOofCalibratedLgbm(params=v1_params, method="sigmoid", n_oof_folds=4)
        m_oof_unw.fit(oof_tr, y_oof_tr)
        p_oof_unw = m_oof_unw.predict_raw_proba(ev)

        m_oof_w = PooledOofCalibratedLgbm(params=v1_params, method="sigmoid", n_oof_folds=4)
        m_oof_w.fit(oof_tr, y_oof_tr, sample_weight=w_oof)
        p_oof_w = m_oof_w.predict_raw_proba(ev)

        unw_pr = compute_classification_metrics(
            y_ev,
            p_oof_unw,
            ev["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )["pr_auc"]
        w_pr = compute_classification_metrics(
            y_ev,
            p_oof_w,
            ev["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )["pr_auc"]

        shock_audit.append(
            {
                "fold": fold.name,
                "eval_window": f"{fold.eval_weeks[0]}..{fold.eval_weeks[-1]}",
                "core_train_end": str(fold.core_train_weeks[-1]),
                "oof_train_end": str(oof_tr["week_start"].max()),
                "n_shock_rows_in_core_train": n_shock_core,
                "n_shock_rows_in_oof_train": n_shock_oof,
                "oof_unweighted_pr_auc": round(unw_pr, 4),
                "oof_weighted_025_pr_auc": round(w_pr, 4),
            }
        )

        # Record ties, fold predictions, and per-fold lift (Task 1 & Task 8)
        fold_base = float(np.mean(y_ev))
        lgb_fold_m = compute_classification_metrics(
            y_ev,
            preds_fold["lightgbm_raw"],
            ev["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )
        cal_fold_m = compute_classification_metrics(
            y_ev,
            preds_fold["calendar_age"],
            ev["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )
        per_fold_lift.append(
            {
                "fold": fold.name,
                "eval_window": f"{fold.eval_weeks[0]}..{fold.eval_weeks[-1]}",
                "base_rate": round(fold_base, 4),
                "lightgbm_raw_p50": round(lgb_fold_m["precision_at_k"][50], 4),
                "lightgbm_raw_lift": round(lgb_fold_m["precision_at_k"][50] / fold_base, 2),
                "calendar_age_p50": round(cal_fold_m["precision_at_k"][50], 4),
                "calendar_age_lift": round(cal_fold_m["precision_at_k"][50] / fold_base, 2),
            }
        )

        for mname, sc in preds_fold.items():
            ts = compute_tie_stats(sc)
            ts["fold"] = fold.name
            tie_table[mname].append(ts)

            part = ev[["family_id", "week_start", "weeks_since_first_sale", "y_4w"]].copy()
            part["score"] = sc
            val_store[mname].append(part)

    # Aggregate validation metrics across all 4 folds
    concat_val = {m: pd.concat(frames, ignore_index=True) for m, frames in val_store.items()}
    agg_val: dict[str, dict[str, Any]] = {}
    for m, cdf in concat_val.items():
        yt = cdf["y_4w"].to_numpy(dtype=int)
        ys = cdf["score"].to_numpy(dtype=float)
        wks = cdf["week_start"].to_numpy()
        fams = cdf["family_id"].to_numpy()

        cm = compute_classification_metrics(
            yt, ys, wks, capacities=CAPACITIES, primary_k=PRIMARY_K, n_bootstrap=300, seed=42
        )
        cm["ece"] = compute_ece(yt, ys, n_bins=10)
        cm["lead_time_top_k"] = compute_lead_time_top_k(
            fams, wks, ys, yt, val_onsets, top_k=PRIMARY_K, horizon_weeks=4
        )
        tau = choose_threshold_for_capacity(ys, wks, target_k=PRIMARY_K)
        cm["lead_time_threshold"] = compute_lead_time_metrics(
            fams, wks, ys, yt, val_onsets, threshold=tau, horizon_weeks=4
        )
        agg_val[m] = cm

    # Task 5: Paired week-block bootstrap on metric DIFFERENCES
    lgb_df = concat_val["lightgbm_raw"]
    paired_diffs: dict[str, Any] = {}
    for baseline_name in ("calendar_age", "sale_week_calendar"):
        base_df = concat_val[baseline_name]
        paired_diffs[f"lightgbm_raw_minus_{baseline_name}"] = compute_paired_bootstrap_diff(
            y_true=lgb_df["y_4w"].to_numpy(dtype=int),
            scores_a=lgb_df["score"].to_numpy(dtype=float),
            scores_b=base_df["score"].to_numpy(dtype=float),
            weeks=lgb_df["week_start"].to_numpy(),
            family_ids=lgb_df["family_id"].to_numpy(),
            true_onsets=val_onsets,
            primary_k=PRIMARY_K,
            n_bootstrap=300,
            seed=42,
        )
    # Also paired diff for calendar-offset LightGBM vs calendar_age and vs lightgbm_raw
    off_df = concat_val["lightgbm_calendar_offset"]
    paired_diffs["calendar_offset_minus_calendar_age"] = compute_paired_bootstrap_diff(
        y_true=off_df["y_4w"].to_numpy(dtype=int),
        scores_a=off_df["score"].to_numpy(dtype=float),
        scores_b=concat_val["calendar_age"]["score"].to_numpy(dtype=float),
        weeks=off_df["week_start"].to_numpy(),
        family_ids=off_df["family_id"].to_numpy(),
        true_onsets=val_onsets,
        primary_k=PRIMARY_K,
        n_bootstrap=300,
        seed=42,
    )
    paired_diffs["calendar_offset_minus_lightgbm_raw"] = compute_paired_bootstrap_diff(
        y_true=off_df["y_4w"].to_numpy(dtype=int),
        scores_a=off_df["score"].to_numpy(dtype=float),
        scores_b=lgb_df["score"].to_numpy(dtype=float),
        weeks=off_df["week_start"].to_numpy(),
        family_ids=off_df["family_id"].to_numpy(),
        true_onsets=val_onsets,
        primary_k=PRIMARY_K,
        n_bootstrap=300,
        seed=42,
    )

    # Task 8: Per-slice lift (P@50 / base_rate)
    slice_defs: tuple[tuple[str, Any], ...] = (
        ("pre_covid", lambda d: d["week_start"] < COVID_SPLIT_DATE),
        ("covid_regime", lambda d: d["week_start"] >= COVID_SPLIT_DATE),
        ("recent_launch_8_25w", lambda d: d["weeks_since_first_sale"] < 26),
        ("established_26w_plus", lambda d: d["weeks_since_first_sale"] >= 26),
    )
    per_slice_lift: list[dict[str, Any]] = []
    for sname, sfn in slice_defs:
        sub_lgb = lgb_df[sfn(lgb_df)]
        sub_cal = concat_val["calendar_age"][sfn(concat_val["calendar_age"])]
        ml = compute_classification_metrics(
            sub_lgb["y_4w"].to_numpy(dtype=int),
            sub_lgb["score"].to_numpy(dtype=float),
            sub_lgb["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )
        mc = compute_classification_metrics(
            sub_cal["y_4w"].to_numpy(dtype=int),
            sub_cal["score"].to_numpy(dtype=float),
            sub_cal["week_start"].to_numpy(),
            capacities=(50,),
            primary_k=50,
            n_bootstrap=0,
        )
        br = ml["base_rate"]
        per_slice_lift.append(
            {
                "slice": sname,
                "n_rows": ml["n_rows"],
                "base_rate": round(br, 4),
                "lightgbm_raw_pr_auc": round(ml["pr_auc"], 4),
                "lightgbm_raw_p50": round(ml["precision_at_k"][50], 4),
                "lightgbm_raw_lift": round(ml["precision_at_k"][50] / br, 2) if br > 0 else 0.0,
                "calendar_age_pr_auc": round(mc["pr_auc"], 4),
                "calendar_age_p50": round(mc["precision_at_k"][50], 4),
                "calendar_age_lift": round(mc["precision_at_k"][50] / br, 2) if br > 0 else 0.0,
            }
        )

    # Strip raw lead_times lists before JSON serialization for readability
    agg_clean: dict[str, Any] = {}
    for m, d in agg_val.items():
        d_copy = dict(d)
        d_copy["lead_time_top_k"] = {
            k: v for k, v in d["lead_time_top_k"].items() if k != "lead_times"
        }
        d_copy["lead_time_threshold"] = {
            k: v for k, v in d["lead_time_threshold"].items() if k != "lead_times"
        }
        agg_clean[m] = d_copy

    payload = {
        "holdout_v1_ties_readonly": holdout_v1_ties,
        "validation_ties": tie_table,
        "validation_aggregate": agg_clean,
        "paired_bootstrap_diffs": paired_diffs,
        "shock_weighting_audit": shock_audit,
        "per_fold_lift": per_fold_lift,
        "per_slice_lift": per_slice_lift,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    res = run_phase25_diagnostics()
    print(json.dumps(res["holdout_v1_ties_readonly"], indent=2))
    print("Shock audit:", json.dumps(res["shock_weighting_audit"], indent=2))
    print("Paired diffs:", json.dumps(res["paired_bootstrap_diffs"], indent=2))
