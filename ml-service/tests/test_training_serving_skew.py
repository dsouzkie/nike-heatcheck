from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from heatcheck_ml.export_model import export_native_bundle
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.train import PooledOofCalibratedLgbm

from heatcheck_ml_service.app import create_app


def test_training_serving_skew_within_1e9(tmp_path: Path) -> None:
    """Service /score raw_score and calibrated_prob must match offline model within 1e-9."""
    rng = np.random.default_rng(77)
    start = date(2020, 1, 6)
    rows = []
    for wi in range(18):
        wk = start + timedelta(weeks=wi)
        for fi in range(20):
            vel = float(rng.uniform(0.4, 1.4))
            y = int(rng.uniform() < (0.5 if vel < 0.85 else 0.1))
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["family_id"] = f"F{fi:03d}"
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
    df = pd.DataFrame(rows)
    # Inject a couple of NaNs to verify missing-value parity between offline and service
    df.loc[0, "avg_customer_age"] = np.nan
    df.loc[1, "variant_growth_4w"] = np.nan

    model = PooledOofCalibratedLgbm(
        params={"n_estimators": 25, "num_leaves": 7, "random_state": 42},
        method="sigmoid",
        n_oof_folds=3,
        gap_weeks=2,
    )
    model.fit(df, df["y_4w"].to_numpy(dtype=int))

    bundle_dir = tmp_path / "model"
    export_native_bundle(
        model=model,
        train_df=df,
        out_dir=bundle_dir,
        model_version="lgbm-skew-test",
        data_cutoff=str(df["week_start"].max()),
    )

    cohort = df.iloc[:25].reset_index(drop=True)
    offline_raw = model.predict_raw_proba(cohort)
    offline_cal = model.predict_proba(cohort)

    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=tmp_path / "scores"))
    items = []
    for idx, row in cohort.iterrows():
        feats = {col: (None if pd.isna(row[col]) else float(row[col])) for col in FEATURE_COLUMNS}
        items.append({"family_id": f"FAM_{idx:03d}", "features": feats})

    resp = client.post("/score", json={"items": items})
    assert resp.status_code == 200
    service_results = resp.json()["results"]
    assert len(service_results) == len(cohort)

    service_raw = np.array([r["raw_score"] for r in service_results], dtype=float)
    service_cal = np.array([r["calibrated_prob"] for r in service_results], dtype=float)

    max_raw_diff = float(np.max(np.abs(service_raw - offline_raw)))
    max_cal_diff = float(np.max(np.abs(service_cal - offline_cal)))
    assert max_raw_diff <= 1e-9, f"Raw score skew {max_raw_diff} > 1e-9"
    assert max_cal_diff <= 1e-9, f"Calibrated prob skew {max_cal_diff} > 1e-9"
