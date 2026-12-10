from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from heatcheck_ml.export_model import export_native_bundle
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.score_week import InMemoryEventPublisher, run_weekly_scoring
from heatcheck_ml.train import PooledOofCalibratedLgbm

from heatcheck_ml_service.app import create_app


def _values_equal(a: object, b: object) -> bool:
    a_nan = a is None or (isinstance(a, float) and math.isnan(a))
    b_nan = b is None or (isinstance(b, float) and math.isnan(b))
    if a_nan and b_nan:
        return True
    if a_nan or b_nan:
        return False
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=1e-12)  # type: ignore[arg-type]


def test_training_serving_skew_and_snapshot_parity_over_200_rows_and_8_weeks(
    tmp_path: Path,
) -> None:
    """Verify >= 200 (family, week) rows across >= 8 weeks:
    1. feature_snapshot.parquet equals curated family_week_features.parquet.
    2. ml-service /score (raw_score & calibrated_prob) matches offline model within 1e-9.
    """
    rng = np.random.default_rng(77)
    start = date(2020, 1, 6)
    n_weeks = 22
    n_fams = 30
    rows = []
    for wi in range(n_weeks):
        wk = start + timedelta(weeks=wi)
        for fi in range(n_fams):
            vel = float(rng.uniform(0.4, 1.4))
            y = int(rng.uniform() < (0.5 if vel < 0.85 else 0.1))
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["family_id"] = f"F{fi:03d}"
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
    df = pd.DataFrame(rows)
    # Inject NaNs across multiple rows/weeks to verify missing-value parity
    df.loc[0, "avg_customer_age"] = np.nan
    df.loc[15, "variant_growth_4w"] = np.nan
    df.loc[400, "velocity_ratio"] = np.nan

    all_weeks = sorted(df["week_start"].unique())
    train_weeks = all_weeks[:14]
    eval_weeks = all_weeks[14:]  # 8 distinct weeks x 30 families = 240 rows (>= 200, >= 8 weeks)
    assert len(eval_weeks) == 8

    train_df = df[df["week_start"].isin(train_weeks)].copy()
    model = PooledOofCalibratedLgbm(
        params={"n_estimators": 25, "num_leaves": 7, "random_state": 42},
        method="sigmoid",
        n_oof_folds=3,
        gap_weeks=2,
    )
    model.fit(train_df, train_df["y_4w"].to_numpy(dtype=int))

    bundle_dir = tmp_path / "model"
    export_native_bundle(
        model=model,
        train_df=train_df,
        out_dir=bundle_dir,
        model_version="lgbm-skew-240",
        data_cutoff=str(all_weeks[13]),
    )

    feat_path = tmp_path / "family_week_features.parquet"
    lbl_path = tmp_path / "family_week_labels.parquet"
    lbl_df = df[["family_id", "week_start"]].copy()
    lbl_df["is_eligible"] = True
    con = duckdb.connect()
    try:
        con.register("df", df)
        con.register("lbl_df", lbl_df)
        con.execute(f"COPY df TO '{feat_path.as_posix()}' (FORMAT PARQUET)")
        con.execute(f"COPY lbl_df TO '{lbl_path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()

    # Run weekly scoring across all 8 eval weeks to persist 8 feature_snapshot.parquet files
    scores_dir = tmp_path / "scores"
    for wk in eval_weeks:
        run_weekly_scoring(
            week=str(wk),
            features_path=feat_path,
            labels_path=lbl_path,
            model_dir=bundle_dir,
            scores_dir=scores_dir,
            publisher=InMemoryEventPublisher(),
            top_k=5,
        )

    # Load all 240 rows from feature_snapshot.parquet and verify exact equality with curated table
    snap_frames: list[pd.DataFrame] = []
    con = duckdb.connect()
    try:
        for wk in eval_weeks:
            snap_file = (scores_dir / f"week={wk}" / "feature_snapshot.parquet").as_posix()
            snap_frames.append(con.execute(f"SELECT * FROM read_parquet('{snap_file}')").df())
    finally:
        con.close()

    snaps = pd.concat(snap_frames, ignore_index=True)
    snaps["week_start"] = pd.to_datetime(snaps["week_start"]).dt.date
    curated_eval = (
        df[df["week_start"].isin(eval_weeks)]
        .sort_values(["week_start", "family_id"])
        .reset_index(drop=True)
    )
    snaps = snaps.sort_values(["week_start", "family_id"]).reset_index(drop=True)

    assert len(snaps) == 240
    assert snaps["week_start"].nunique() == 8
    assert list(snaps["family_id"]) == list(curated_eval["family_id"])
    assert list(snaps["week_start"]) == list(curated_eval["week_start"])
    for col in FEATURE_COLUMNS:
        for sv, cv in zip(snaps[col], curated_eval[col], strict=True):
            assert _values_equal(sv, cv), f"Snapshot mismatch on {col}: {sv!r} != {cv!r}"

    # Now verify <= 1e-9 training-serving skew across the exact same 240 rows (8 weeks)
    offline_raw = model.predict_raw_proba(curated_eval)
    offline_cal = model.predict_proba(curated_eval)

    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))
    items = [
        {
            "family_id": f"{row['family_id']}_{row['week_start']}",
            "features": {
                col: (None if pd.isna(row[col]) else float(row[col])) for col in FEATURE_COLUMNS
            },
        }
        for _, row in snaps.iterrows()
    ]
    resp = client.post("/score", json={"items": items})
    assert resp.status_code == 200
    service_results = resp.json()["results"]
    assert len(service_results) == 240

    service_raw = np.array([r["raw_score"] for r in service_results], dtype=float)
    service_cal = np.array([r["calibrated_prob"] for r in service_results], dtype=float)

    max_raw_diff = float(np.max(np.abs(service_raw - offline_raw)))
    max_cal_diff = float(np.max(np.abs(service_cal - offline_cal)))
    assert max_raw_diff <= 1e-9, f"Raw score skew {max_raw_diff} > 1e-9"
    assert max_cal_diff <= 1e-9, f"Calibrated prob skew {max_cal_diff} > 1e-9"
