from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from heatcheck_ml.export_model import (
    NativeModelBundle,
    export_native_bundle,
    select_training_rows,
)
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.train import PooledOofCalibratedLgbm


def _tiny_train_df(n_weeks: int = 20, n_fams: int = 20, seed: int = 9) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = date(2019, 10, 7)
    rows = []
    for wi in range(n_weeks):
        wk = start + timedelta(weeks=wi)
        for fi in range(n_fams):
            vel = float(rng.uniform(0.4, 1.4))
            y = int(rng.uniform() < (0.45 if vel < 0.8 else 0.1))
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["family_id"] = f"F{fi:03d}"
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
    return pd.DataFrame(rows)


def test_native_bundle_export_and_reload_match_offline_within_1e9(tmp_path: Path) -> None:
    df = _tiny_train_df()
    y = df["y_4w"].to_numpy(dtype=int)
    model = PooledOofCalibratedLgbm(
        params={"n_estimators": 25, "num_leaves": 7, "random_state": 42},
        method="sigmoid",
        n_oof_folds=3,
        gap_weeks=2,
    )
    model.fit(df, y)

    out_dir = tmp_path / "lgbm-test-v2"
    export_native_bundle(
        model=model,
        train_df=df,
        out_dir=out_dir,
        model_version="lgbm-test-v2",
        data_cutoff=str(df["week_start"].max()),
    )

    assert (out_dir / "model.txt").is_file()
    assert (out_dir / "metadata.json").is_file()

    meta = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    assert meta["model_version"] == "lgbm-test-v2"
    assert meta["artifact_format"] == "lightgbm_native_txt_plus_json"
    assert meta["holdout_status"] == "spent_excluded_from_training"
    assert "feature_bounds_p1_p99" in meta
    assert len(meta["feature_bounds_p1_p99"]) == len(FEATURE_COLUMNS)
    # p1 <= p99 for every feature
    for col, (lo, hi) in meta["feature_bounds_p1_p99"].items():
        assert lo <= hi, f"Invalid p1/p99 bounds for {col}: {lo} > {hi}"

    bundle = NativeModelBundle.load(out_dir)
    sample = df.iloc[:25]
    raw_offline = model.predict_raw_proba(sample)
    cal_offline = model.predict_proba(sample)
    raw_loaded, cal_loaded = bundle.score_matrix(
        sample[list(FEATURE_COLUMNS)].to_numpy(dtype=float)
    )

    assert np.allclose(raw_loaded, raw_offline, rtol=0.0, atol=1e-9)
    assert np.allclose(cal_loaded, cal_offline, rtol=0.0, atol=1e-9)


def test_select_training_rows_excludes_rows_whose_label_window_exceeds_cutoff() -> None:
    """Every training row must have week_start + (N + 1) weeks <= data_cutoff."""
    df = _tiny_train_df(n_weeks=20, n_fams=5)
    cutoff = date(2020, 1, 20)
    selected = select_training_rows(df, data_cutoff=cutoff, horizon_weeks=4)
    assert len(selected) > 0
    max_allowed_week = cutoff - timedelta(weeks=5)  # N + 1 = 5 weeks
    assert selected["week_start"].max() <= max_allowed_week
    for wk in selected["week_start"]:
        assert wk + timedelta(weeks=5) <= cutoff
