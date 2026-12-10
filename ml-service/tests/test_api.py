from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
from heatcheck_ml.export_model import export_native_bundle
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.train import PooledOofCalibratedLgbm

from heatcheck_ml_service.app import create_app


def _build_fixture_bundle_and_snapshot(tmp_path: Path) -> tuple[Path, Path, dict[str, float]]:
    rng = np.random.default_rng(13)
    start = date(2020, 1, 6)
    rows = []
    for wi in range(18):
        wk = start + timedelta(weeks=wi)
        for fi in range(20):
            vel = float(rng.uniform(0.4, 1.4))
            y = int(rng.uniform() < (0.5 if vel < 0.85 else 0.1))
            row = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["active_variants"] = float(rng.integers(2, 12))
            row["variant_growth_4w"] = float(rng.uniform(-0.2, 0.6))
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
        model_version="lgbm-test-v2",
        data_cutoff=str(df["week_start"].max()),
    )

    # Persist a feature snapshot for week 2020-05-04
    scores_dir = tmp_path / "scores"
    snap_dir = scores_dir / "week=2020-05-04"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_df = df.iloc[:5][["family_id", *FEATURE_COLUMNS]].copy()
    snap_df["week_start"] = date(2020, 5, 4)
    con = duckdb.connect()
    try:
        con.register("snap_df", snap_df)
        snap_file = (snap_dir / "feature_snapshot.parquet").as_posix()
        con.execute(f"COPY snap_df TO '{snap_file}' (FORMAT PARQUET)")
    finally:
        con.close()

    sample_features = {col: float(snap_df.iloc[0][col]) for col in FEATURE_COLUMNS}
    return bundle_dir, scores_dir, sample_features


def test_health_and_score_rank_in_request(tmp_path: Path) -> None:
    bundle_dir, scores_dir, sample_features = _build_fixture_bundle_and_snapshot(tmp_path)
    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"
    assert h.json()["model_version"] == "lgbm-test-v2"

    f1 = dict(sample_features, velocity_ratio=0.45)
    f2 = dict(sample_features, velocity_ratio=1.35)
    resp = client.post(
        "/score",
        json={
            "items": [
                {"family_id": "F001", "features": f1},
                {"family_id": "F002", "features": f2},
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["model_version"] == "lgbm-test-v2"
    results = body["results"]
    assert len(results) == 2
    ranks = sorted(r["rank_in_request"] for r in results)
    assert ranks == [1, 2]
    # Item with higher raw_score must have rank_in_request == 1
    by_rank = {r["rank_in_request"]: r for r in results}
    assert by_rank[1]["raw_score"] >= by_rank[2]["raw_score"]
    assert 0.0 <= by_rank[1]["calibrated_prob"] <= 1.0


def test_explain_reads_feature_snapshot_and_returns_log_odds(tmp_path: Path) -> None:
    bundle_dir, scores_dir, _ = _build_fixture_bundle_and_snapshot(tmp_path)
    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))

    resp = client.post(
        "/explain",
        json={"family_id": "F000", "week": "2020-05-04", "top_k": 3},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["family_id"] == "F000"
    assert body["model_version"] == "lgbm-test-v2"
    assert len(body["reasons"]) == 3
    for r in body["reasons"]:
        assert r["unit"] == "log-odds"
        assert "log-odds" in r["text"]

    # Missing family/week returns 404
    missing = client.post(
        "/explain",
        json={"family_id": "NO_SUCH_FAM", "week": "2020-05-04", "top_k": 3},
    )
    assert missing.status_code == 404


def test_whatif_applies_edits_and_rejects_out_of_p1_p99_bounds(tmp_path: Path) -> None:
    bundle_dir, scores_dir, _ = _build_fixture_bundle_and_snapshot(tmp_path)
    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))

    # Valid edit within p1/p99
    ok = client.post(
        "/whatif",
        json={
            "family_id": "F000",
            "week": "2020-05-04",
            "edits": [{"feature": "active_variants", "mode": "multiply", "value": 0.8}],
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["disclaimer"] == "Model sensitivity analysis, not causal effect."
    assert "delta_raw_score" in body
    assert "delta_calibrated_prob" in body

    # Out-of-bounds edit (way outside p1/p99) -> HTTP 422
    bad = client.post(
        "/whatif",
        json={
            "family_id": "F000",
            "week": "2020-05-04",
            "edits": [{"feature": "velocity_ratio", "mode": "set", "value": 9999.0}],
        },
    )
    assert bad.status_code == 422


def test_openapi_contract_matches_committed_file(tmp_path: Path) -> None:
    bundle_dir, scores_dir, _ = _build_fixture_bundle_and_snapshot(tmp_path)
    app = create_app(model_dir=bundle_dir, scores_dir=scores_dir)
    committed = Path(__file__).resolve().parents[1] / "openapi.json"
    assert committed.is_file(), "ml-service/openapi.json must be committed"
    expected = json.loads(committed.read_text(encoding="utf-8"))
    assert app.openapi() == expected


def test_snapshots_preloaded_in_memory_without_per_request_duckdb(
    tmp_path: Path, monkeypatch: object
) -> None:
    import heatcheck_ml_service.model_store as ms

    bundle_dir, scores_dir, _ = _build_fixture_bundle_and_snapshot(tmp_path)
    client = TestClient(create_app(model_dir=bundle_dir, scores_dir=scores_dir))

    def _forbid_duckdb(*args: object, **kwargs: object) -> None:
        raise AssertionError("duckdb.connect must not be called on hot /explain or /whatif path")

    monkeypatch.setattr(ms.duckdb, "connect", _forbid_duckdb)  # type: ignore[attr-defined]
    exp = client.post("/explain", json={"family_id": "F000", "week": "2020-05-04", "top_k": 3})
    assert exp.status_code == 200
    wif = client.post(
        "/whatif",
        json={
            "family_id": "F000",
            "week": "2020-05-04",
            "edits": [{"feature": "active_variants", "mode": "multiply", "value": 0.8}],
        },
    )
    assert wif.status_code == 200


def test_committed_whatif_bounds_matches_serving_model_metadata() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    bounds_path = repo_root / "metrics" / "whatif_bounds.json"
    assert bounds_path.is_file(), "metrics/whatif_bounds.json must be committed"
    bounds = json.loads(bounds_path.read_text(encoding="utf-8"))
    assert bounds["model_version"] == "lgbm-oof-sigmoid-v2"
    assert "velocity_ratio" in bounds["bounds_p1_p99"]

    meta_path = repo_root / "data" / "models" / "lgbm-oof-sigmoid-v2" / "metadata.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        assert bounds["model_version"] == meta["model_version"]
        assert bounds["bounds_p1_p99"] == meta["feature_bounds_p1_p99"]
