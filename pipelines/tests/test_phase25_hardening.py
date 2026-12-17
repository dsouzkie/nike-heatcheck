from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.metrics import (
    compute_ece,
    compute_lead_time_metrics,
    compute_lead_time_top_k,
    compute_paired_bootstrap_diff,
    compute_tie_stats,
)
from heatcheck_ml.train import (
    CalendarOffsetLgbmModel,
    PooledOofCalibratedLgbm,
    compute_shock_sample_weights,
)


def _synthetic_panel(n_weeks: int = 24, n_fams: int = 30, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = date(2019, 10, 7)
    rows = []
    for wi in range(n_weeks):
        wk = start + timedelta(weeks=wi)
        woy = wk.isocalendar().week
        for fi in range(n_fams):
            vel = float(rng.uniform(0.4, 1.4))
            age = int(rng.integers(8, 60))
            logit = -2.0 + 1.8 * (0.9 - vel) + (0.7 if woy in (48, 49, 50) else 0.0)
            p = 1.0 / (1.0 + float(np.exp(-logit)))
            y = int(rng.uniform() < p)
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["weeks_since_first_sale"] = float(age)
            row["week_of_year"] = woy
            row["week_of_year_sin"] = float(np.sin(2.0 * np.pi * woy / 52.0))
            row["week_of_year_cos"] = float(np.cos(2.0 * np.pi * woy / 52.0))
            row["weeks_to_season_end"] = float(26 - woy if woy <= 26 else max(52 - woy, 0))
            row["prior_year_onset"] = 0.0
            row["family_id"] = f"F{fi:03d}"
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
    return pd.DataFrame(rows)


def test_tie_stats_detects_isotonic_tie_blocks() -> None:
    scores = np.array([0.18, 0.18, 0.18, 0.12, 0.12, 0.05])
    stats = compute_tie_stats(scores)
    assert stats["distinct_scores"] == 3
    assert stats["max_score"] == pytest.approx(0.18)
    assert stats["tied_at_max"] == 3


def test_ece_is_zero_for_perfect_calibration_and_positive_for_miscalibrated() -> None:
    y = np.array([0, 0, 0, 0, 0, 1, 1, 1, 1, 1])
    perfect = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0])
    bad = np.full(10, 0.9)
    assert compute_ece(y, perfect, n_bins=5) == pytest.approx(0.0)
    assert compute_ece(y, bad, n_bins=5) == pytest.approx(0.4)


def test_lead_time_returns_none_when_zero_onsets_caught() -> None:
    w0 = date(2020, 1, 6)
    res = compute_lead_time_metrics(
        family_ids=np.array(["A", "B"]),
        weeks=np.array([w0, w0]),
        y_score=np.array([0.1, 0.2]),
        y_true=np.array([1, 0]),
        true_onsets=[("A", w0 + timedelta(weeks=2))],
        threshold=0.95,
        horizon_weeks=4,
    )
    assert res["caught_onsets"] == 0
    assert res["median_lead_time_weeks"] is None
    assert res["iqr_lead_time_weeks"] is None


def test_top_k_per_week_flagging_matches_exact_capacity_k() -> None:
    w0 = date(2020, 1, 6)
    w1 = w0 + timedelta(weeks=1)
    fams = np.array(["A", "B", "C", "D", "A", "B", "C", "D"])
    wks = np.array([w0, w0, w0, w0, w1, w1, w1, w1])
    scores = np.array([0.9, 0.8, 0.2, 0.1, 0.85, 0.75, 0.3, 0.05])
    y_true = np.array([1, 0, 0, 0, 1, 0, 0, 0])
    onsets = [("A", w0 + timedelta(weeks=3))]

    lt = compute_lead_time_top_k(
        family_ids=fams,
        weeks=wks,
        y_score=scores,
        y_true=y_true,
        true_onsets=onsets,
        top_k=2,
        horizon_weeks=4,
    )
    assert lt["flagged_per_week"] == pytest.approx(2.0)
    assert lt["caught_onsets"] == 1
    assert lt["median_lead_time_weeks"] == pytest.approx(3.0)
    assert lt["false_alarms_per_week"] == pytest.approx(1.0)


def test_paired_week_block_bootstrap_returns_positive_diff_ci() -> None:
    w0 = date(2020, 1, 6)
    weeks = np.array([w0 + timedelta(weeks=i // 10) for i in range(60)])
    y_true = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0] * 6)
    good = np.array([0.9, 0.85, 0.2, 0.2, 0.1, 0.1, 0.1, 0.1, 0.05, 0.05] * 6)
    weak = np.array([0.2, 0.2, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5] * 6)
    onsets = [(f"F{w_i}", w0 + timedelta(weeks=w_i + 2)) for w_i in range(6)]
    fams = np.array([f"F{i // 10}" if i % 10 == 0 else f"X{i}" for i in range(60)])

    diff = compute_paired_bootstrap_diff(
        y_true=y_true,
        scores_a=good,
        scores_b=weak,
        weeks=weeks,
        family_ids=fams,
        true_onsets=onsets,
        primary_k=2,
        n_bootstrap=60,
        seed=42,
    )
    assert diff["pr_auc_diff"] > 0.5
    assert diff["pr_auc_diff_ci95"][0] > 0.0
    assert diff["p_at_k_diff"] > 0.5
    assert diff["p_at_k_diff_ci95"][0] > 0.0


def test_shock_weights_assign_025_and_reach_lgbm_fit() -> None:
    df = _synthetic_panel(n_weeks=12, n_fams=10)
    # Shift dates so weeks fall inside 2020-03-02..2020-04-27
    start = date(2020, 2, 17)
    unique_wks = sorted(df["week_start"].unique())
    remap = {old: start + timedelta(weeks=i) for i, old in enumerate(unique_wks)}
    df["week_start"] = df["week_start"].map(remap)

    weights = compute_shock_sample_weights(df["week_start"])
    in_shock = (df["week_start"] >= date(2020, 3, 2)) & (df["week_start"] <= date(2020, 4, 27))
    assert int(in_shock.sum()) > 0
    assert np.all(weights[in_shock.to_numpy()] == pytest.approx(0.25))
    assert np.all(weights[~in_shock.to_numpy()] == pytest.approx(1.0))

    model = PooledOofCalibratedLgbm(params={"n_estimators": 10, "num_leaves": 7}, method="sigmoid")
    with patch.object(model.classifier, "fit", wraps=model.classifier.fit) as spy_fit:
        model.fit(df, df["y_4w"].to_numpy(dtype=int), sample_weight=weights)
        assert spy_fit.called
        passed_w = spy_fit.call_args.kwargs.get("sample_weight")
        assert passed_w is not None
        assert np.allclose(passed_w, weights)


def test_pooled_oof_calibrator_and_calendar_offset_model_produce_valid_outputs() -> None:
    df = _synthetic_panel(n_weeks=24, n_fams=25)
    wks = sorted(df["week_start"].unique())
    tr = df[df["week_start"].isin(wks[:18])]
    ev = df[df["week_start"].isin(wks[20:])]
    y_tr = tr["y_4w"].to_numpy(dtype=int)

    for method in ("sigmoid", "isotonic_smoothed"):
        cal_model = PooledOofCalibratedLgbm(
            params={"n_estimators": 20, "num_leaves": 7},
            method=method,
            n_oof_folds=3,
        )
        cal_model.fit(tr, y_tr)
        raw = cal_model.predict_raw_proba(ev)
        cal = cal_model.predict_proba(ev)
        assert raw.shape == (len(ev),)
        assert cal.shape == (len(ev),)
        assert np.all((cal >= 0.0) & (cal <= 1.0))

    offset_model = CalendarOffsetLgbmModel(params={"n_estimators": 20, "num_leaves": 7})
    offset_model.fit(tr, y_tr)
    raw_off = offset_model.predict_raw_proba(ev)
    assert raw_off.shape == (len(ev),)
    assert np.all((raw_off >= 0.0) & (raw_off <= 1.0))
