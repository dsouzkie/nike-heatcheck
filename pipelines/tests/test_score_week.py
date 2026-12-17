from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from heatcheck_ml_service.app import create_app

from heatcheck_ml.export_model import export_native_bundle
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.score_week import (
    InMemoryEventPublisher,
    deterministic_event_id,
    run_weekly_scoring,
)
from heatcheck_ml.train import PooledOofCalibratedLgbm


def _setup_weekly_fixture(tmp_path: Path) -> tuple[Path, Path, Path, str]:
    rng = np.random.default_rng(21)
    start = date(2020, 1, 6)
    rows = []
    for wi in range(18):
        wk = start + timedelta(weeks=wi)
        for fi in range(25):
            vel = float(rng.uniform(0.4, 1.4))
            y = int(rng.uniform() < (0.5 if vel < 0.85 else 0.1))
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["active_variants"] = float(rng.integers(2, 10))
            row["variant_growth_4w"] = float(rng.uniform(-0.1, 0.5))
            row["family_id"] = f"F{fi:03d}"
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
    df = pd.DataFrame(rows)

    model = PooledOofCalibratedLgbm(
        params={"n_estimators": 20, "num_leaves": 7, "random_state": 42},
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
        model_version="lgbm-job-test",
        data_cutoff=str(df["week_start"].max()),
    )

    target_week = str(df["week_start"].max())
    feat_path = tmp_path / "features.parquet"
    lbl_path = tmp_path / "labels.parquet"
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

    return bundle_dir, feat_path, lbl_path, target_week


def test_weekly_job_persists_snapshot_emits_uuid5_events_and_matches_api_flags(
    tmp_path: Path,
) -> None:
    bundle_dir, feat_path, lbl_path, target_week = _setup_weekly_fixture(tmp_path)
    scores_dir = tmp_path / "scores"
    pub1 = InMemoryEventPublisher()
    pub2 = InMemoryEventPublisher()

    top_k = 5
    summary1 = run_weekly_scoring(
        week=target_week,
        features_path=feat_path,
        labels_path=lbl_path,
        model_dir=bundle_dir,
        scores_dir=scores_dir,
        publisher=pub1,
        top_k=top_k,
    )
    run_weekly_scoring(
        week=target_week,
        features_path=feat_path,
        labels_path=lbl_path,
        model_dir=bundle_dir,
        scores_dir=scores_dir,
        publisher=pub2,
        top_k=top_k,
    )

    assert summary1["n_scored"] == 25
    assert summary1["n_flagged"] == top_k
    assert (scores_dir / f"week={target_week}" / "scores.parquet").is_file()
    assert (scores_dir / f"week={target_week}" / "scores.ndjson").is_file()
    assert (scores_dir / f"week={target_week}" / "feature_snapshot.parquet").is_file()
    ndjson_records = [
        json.loads(line)
        for line in (scores_dir / f"week={target_week}" / "scores.ndjson")
        .read_text(encoding="utf-8")
        .strip()
        .splitlines()
    ]
    assert len(ndjson_records) == 25
    expected_fields = {
        "family_id",
        "week_start",
        "raw_score",
        "calibrated_prob",
        "rank",
        "is_flagged",
        "model_version",
    }
    pq_path = (scores_dir / f"week={target_week}" / "scores.parquet").as_posix()
    con_check = duckdb.connect()
    try:
        pq_rows = (
            con_check.execute(
                "SELECT family_id, CAST(week_start AS VARCHAR) AS week_start, raw_score, "
                "calibrated_prob, rank, is_flagged, model_version "
                f"FROM read_parquet('{pq_path}') "
                "ORDER BY rank ASC"
            )
            .df()
            .to_dict(orient="records")
        )
    finally:
        con_check.close()
    assert len(ndjson_records) == len(pq_rows)
    for nd_row, pq_row in zip(ndjson_records, pq_rows, strict=True):
        assert set(nd_row.keys()) == expected_fields
        assert isinstance(nd_row["family_id"], str)
        assert isinstance(nd_row["week_start"], str)
        assert isinstance(nd_row["raw_score"], float)
        assert isinstance(nd_row["calibrated_prob"], float)
        assert isinstance(nd_row["rank"], int)
        assert isinstance(nd_row["is_flagged"], bool)
        assert isinstance(nd_row["model_version"], str)
        assert nd_row["family_id"] == pq_row["family_id"]
        assert nd_row["week_start"] == pq_row["week_start"]
        assert abs(nd_row["raw_score"] - float(pq_row["raw_score"])) <= 1e-12
        assert abs(nd_row["calibrated_prob"] - float(pq_row["calibrated_prob"])) <= 1e-12
        assert nd_row["rank"] == int(pq_row["rank"])
        assert nd_row["is_flagged"] == bool(pq_row["is_flagged"])
        assert nd_row["model_version"] == pq_row["model_version"]

    # Deterministic uuid5 event_id and schema_version across runs
    assert len(pub1.events) == top_k
    for (_, ev1), (_, ev2) in zip(pub1.events, pub2.events, strict=True):
        assert ev1["schema_version"] == "1.0"
        assert ev1["event_id"] == ev2["event_id"]
        assert ev1["event_id"] == deterministic_event_id(
            ev1["family_id"], target_week, "lgbm-job-test"
        )
        assert ev1["rank"] <= top_k
        assert len(ev1["top_reasons"]) == 3

    # Verify API /score on the exact same cohort agrees on top-K flags and scores (<= 1e-9)
    con = duckdb.connect()
    try:
        snap = con.execute(
            f"SELECT * FROM read_parquet("
            f"'{(scores_dir / f'week={target_week}' / 'feature_snapshot.parquet').as_posix()}')"
        ).df()
        job_scores = con.execute(
            f"SELECT family_id, raw_score, calibrated_prob, rank, is_flagged FROM read_parquet("
            f"'{(scores_dir / f'week={target_week}' / 'scores.parquet').as_posix()}')"
        ).df()
    finally:
        con.close()

    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))
    items = [
        {
            "family_id": str(row["family_id"]),
            "features": {
                col: (None if pd.isna(row[col]) else float(row[col])) for col in FEATURE_COLUMNS
            },
        }
        for _, row in snap.iterrows()
    ]
    api_resp = client.post("/score", json={"items": items})
    assert api_resp.status_code == 200
    api_by_fam = {r["family_id"]: r for r in api_resp.json()["results"]}

    job_flagged = set(job_scores[job_scores["is_flagged"]]["family_id"])
    api_flagged = {fam for fam, r in api_by_fam.items() if r["rank_in_request"] <= top_k}
    assert job_flagged == api_flagged

    for _, row in job_scores.iterrows():
        api_r = api_by_fam[str(row["family_id"])]
        assert abs(float(row["raw_score"]) - float(api_r["raw_score"])) <= 1e-9
        assert abs(float(row["calibrated_prob"]) - float(api_r["calibrated_prob"])) <= 1e-9
        assert int(row["rank"]) == int(api_r["rank_in_request"])

    # Also verify /explain reads the persisted feature_snapshot seamlessly
    top_fam = next(iter(job_flagged))
    exp = client.post("/explain", json={"family_id": top_fam, "week": target_week, "top_k": 3})
    assert exp.status_code == 200
    assert len(exp.json()["reasons"]) == 3


def test_score_week_ndjson_matches_parquet_row_for_row(tmp_path: Path) -> None:
    bundle_dir, feat_path, lbl_path, target_week = _setup_weekly_fixture(tmp_path)
    scores_dir = tmp_path / "scores"
    pub = InMemoryEventPublisher()
    summary = run_weekly_scoring(
        week=target_week,
        features_path=feat_path,
        labels_path=lbl_path,
        model_dir=bundle_dir,
        scores_dir=scores_dir,
        publisher=pub,
        top_k=5,
    )
    assert summary["n_scored"] == 25

    ndjson_path = scores_dir / f"week={target_week}" / "scores.ndjson"
    pq_path = (scores_dir / f"week={target_week}" / "scores.parquet").as_posix()
    assert ndjson_path.is_file()

    ndjson_rows = [
        json.loads(line) for line in ndjson_path.read_text(encoding="utf-8").strip().splitlines()
    ]
    con = duckdb.connect()
    try:
        pq_rows = (
            con.execute(
                "SELECT family_id, CAST(week_start AS VARCHAR) AS week_start, raw_score, "
                "calibrated_prob, rank, is_flagged, model_version "
                f"FROM read_parquet('{pq_path}') "
                "ORDER BY rank ASC"
            )
            .df()
            .to_dict(orient="records")
        )
    finally:
        con.close()

    expected_fields = {
        "family_id",
        "week_start",
        "raw_score",
        "calibrated_prob",
        "rank",
        "is_flagged",
        "model_version",
    }
    assert len(ndjson_rows) == len(pq_rows) == 25
    for nd_row, pq_row in zip(ndjson_rows, pq_rows, strict=True):
        assert set(nd_row.keys()) == expected_fields
        assert isinstance(nd_row["family_id"], str)
        assert isinstance(nd_row["week_start"], str)
        assert isinstance(nd_row["raw_score"], float)
        assert isinstance(nd_row["calibrated_prob"], float)
        assert isinstance(nd_row["rank"], int)
        assert isinstance(nd_row["is_flagged"], bool)
        assert isinstance(nd_row["model_version"], str)
        assert nd_row["family_id"] == pq_row["family_id"]
        assert nd_row["week_start"] == pq_row["week_start"]
        assert abs(nd_row["raw_score"] - float(pq_row["raw_score"])) <= 1e-12
        assert abs(nd_row["calibrated_prob"] - float(pq_row["calibrated_prob"])) <= 1e-12
        assert nd_row["rank"] == int(pq_row["rank"])
        assert nd_row["is_flagged"] == bool(pq_row["is_flagged"])
        assert nd_row["model_version"] == pq_row["model_version"]
