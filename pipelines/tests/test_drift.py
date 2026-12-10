"""Unit tests for weekly feature & score drift detection (PSI/KS, ADR-0028).

Note: The deliberately shifted dataset test proves calculation and alert wiring only,
not that 0.10 / 0.25 are optimal business thresholds.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from heatcheck_ml.drift import (
    MIN_SAMPLES,
    DriftReference,
    compute_drift_report,
    fit_drift_reference,
)


def _make_df(n: int, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        {
            "active_variants": rng.integers(1, 15, size=n).astype(float),
            "velocity_ratio": rng.normal(1.0, 0.3, size=n),
            "constant_feat": np.full(n, 5.0),
            "raw_score": rng.normal(-1.2, 0.8, size=n),
        }
    )


def test_identical_distributions_yield_zero_psi_and_ok_status() -> None:
    df = _make_df(500, seed=7)
    ref = fit_drift_reference(
        df,
        feature_cols=["active_variants", "velocity_ratio", "constant_feat"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )
    report = compute_drift_report(ref, df, week_start="2020-05-25")

    assert report["status"] == "OK"
    assert report["max_psi"] < 1e-6
    assert report["score_drift"]["psi"] < 1e-6
    assert report["score_drift"]["ks"] < 1e-6


def test_deliberately_shifted_dataset_triggers_critical_drift_wiring() -> None:
    """Proves end-to-end calculation & alert wiring only (not threshold validity)."""
    ref_df = _make_df(600, seed=1)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["active_variants", "velocity_ratio"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )

    shifted = ref_df.copy()
    shifted["velocity_ratio"] = shifted["velocity_ratio"] + 2.5
    shifted["raw_score"] = shifted["raw_score"] + 2.0

    report = compute_drift_report(ref, shifted, week_start="2020-05-25")
    assert report["status"] == "CRITICAL"
    assert report["max_psi"] >= 0.25
    assert report["features"]["velocity_ratio"]["psi"] >= 0.25
    assert report["score_drift"]["psi"] >= 0.25


def test_empty_bin_smoothing_avoids_inf_and_nan() -> None:
    ref_df = _make_df(500, seed=2)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["velocity_ratio"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )
    # Concentrate all current values into a narrow band -> most decile bins are empty
    narrow = ref_df.copy()
    narrow["velocity_ratio"] = 1.0
    report = compute_drift_report(ref, narrow, week_start="2020-05-25")

    psi = report["features"]["velocity_ratio"]["psi"]
    assert math.isfinite(psi)
    assert psi > 0.25


def test_constant_feature_identical_and_shifted() -> None:
    ref_df = _make_df(400, seed=3)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["constant_feat"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )

    same = compute_drift_report(ref, ref_df, week_start="2020-05-25")
    assert same["features"]["constant_feat"]["psi"] == 0.0
    assert same["features"]["constant_feat"]["status"] == "OK"

    shifted = ref_df.copy()
    shifted["constant_feat"] = 9.0
    diff = compute_drift_report(ref, shifted, week_start="2020-05-25")
    assert diff["features"]["constant_feat"]["status"] == "CONSTANT_REFERENCE_SHIFTED"
    assert math.isfinite(diff["features"]["constant_feat"]["psi"])
    assert diff["features"]["constant_feat"]["psi"] >= 0.25


def test_nan_handling_tracks_missing_rate_and_computes_psi_over_finite_values() -> None:
    ref_df = _make_df(500, seed=4)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["velocity_ratio"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )
    cur = ref_df.copy()
    cur.loc[:99, "velocity_ratio"] = np.nan  # 20% NaN, still 400 finite >= MIN_SAMPLES
    report = compute_drift_report(ref, cur, week_start="2020-05-25")

    feat = report["features"]["velocity_ratio"]
    assert abs(feat["cur_missing_rate"] - 0.20) < 1e-6
    assert feat["ref_missing_rate"] == 0.0
    assert math.isfinite(feat["psi"])
    assert feat["n_finite"] == 400


def test_below_minimum_samples_returns_insufficient_samples_and_does_not_alert() -> None:
    ref_df = _make_df(500, seed=5)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["velocity_ratio"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )
    tiny = _make_df(MIN_SAMPLES - 50, seed=9)
    tiny["velocity_ratio"] = tiny["velocity_ratio"] + 10.0  # huge shift, but too few rows
    report = compute_drift_report(ref, tiny, week_start="2020-05-25")

    assert report["features"]["velocity_ratio"]["status"] == "INSUFFICIENT_SAMPLES"
    assert report["status"] == "INSUFFICIENT_SAMPLES"


def test_fixed_reference_bins_roundtrip_json(tmp_path: Path) -> None:
    ref_df = _make_df(400, seed=6)
    ref = fit_drift_reference(
        ref_df,
        feature_cols=["active_variants", "velocity_ratio"],
        score_col="raw_score",
        train_end="2020-04-20",
        model_version="lgbm-oof-sigmoid-v2",
    )
    out = tmp_path / "drift_reference.json"
    out.write_text(json.dumps(ref.to_dict(), indent=2), encoding="utf-8")
    loaded = DriftReference.from_dict(json.loads(out.read_text(encoding="utf-8")))

    assert loaded.train_end == "2020-04-20"
    assert loaded.feature_bins["velocity_ratio"].edges == ref.feature_bins["velocity_ratio"].edges
