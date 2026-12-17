"""Native LightGBM (model.txt) + JSON (metadata.json) model bundle export & loader (ADR-0015)."""

from __future__ import annotations

import argparse
import json
import pickle
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
import shap

from heatcheck_ml.evaluate import load_modeling_dataset
from heatcheck_ml.explain import ShapReason, format_reason_text
from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.train import DEFAULT_LGBM_PARAMS, PooledOofCalibratedLgbm

DEFAULT_DATA_CUTOFF = "2020-05-25"
DEFAULT_MODEL_VERSION = "lgbm-oof-sigmoid-v2"


def select_training_rows(
    df: pd.DataFrame,
    data_cutoff: date,
    horizon_weeks: int = 4,
) -> pd.DataFrame:
    """Keep only rows whose full label + persistence window (week_start + N + 1) <= data_cutoff."""
    max_train_week = data_cutoff - timedelta(weeks=horizon_weeks + 1)
    return df[df["week_start"] <= max_train_week].copy()


def _logit(p: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.asarray(p, dtype=float), 1e-5, 1.0 - 1e-5)
    return np.asarray(np.log(clipped / (1.0 - clipped)), dtype=float)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return np.asarray(1.0 / (1.0 + np.exp(-np.clip(x, -50.0, 50.0))), dtype=float)


@dataclass
class NativeModelBundle:
    """Portable LightGBM Booster + JSON sigmoid calibrator + p1/p99 bounds (zero pickle)."""

    booster: lgb.Booster
    metadata: dict[str, Any]
    _explainer: shap.TreeExplainer | None = None

    @property
    def model_version(self) -> str:
        return str(self.metadata["model_version"])

    @property
    def feature_columns(self) -> tuple[str, ...]:
        return tuple(str(c) for c in self.metadata["feature_columns"])

    @property
    def feature_bounds_p1_p99(self) -> dict[str, tuple[float, float]]:
        raw = self.metadata["feature_bounds_p1_p99"]
        return {str(k): (float(v[0]), float(v[1])) for k, v in raw.items()}

    @classmethod
    def load(cls, bundle_dir: Path) -> NativeModelBundle:
        model_txt = bundle_dir / "model.txt"
        meta_json = bundle_dir / "metadata.json"
        if not model_txt.is_file() or not meta_json.is_file():
            raise FileNotFoundError(
                f"Expected native bundle files 'model.txt' and 'metadata.json' in '{bundle_dir}'"
            )
        booster = lgb.Booster(model_file=str(model_txt))
        metadata = json.loads(meta_json.read_text(encoding="utf-8"))
        return cls(booster=booster, metadata=metadata)

    def score_matrix(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return (raw_scores, calibrated_probs) for feature matrix x (n, len(feature_columns))."""
        arr = np.asarray(x, dtype=float)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        raw = np.asarray(self.booster.predict(arr), dtype=float)
        cal_cfg = self.metadata.get("sigmoid_calibrator")
        if cal_cfg is not None:
            coef = float(cal_cfg["coef"])
            intercept = float(cal_cfg["intercept"])
            cal = _sigmoid(coef * _logit(raw) + intercept)
        else:
            cal = np.clip(raw, 0.0, 1.0)
        return np.clip(raw, 0.0, 1.0), np.clip(cal, 0.0, 1.0)

    def explain_matrix(self, x: np.ndarray, top_k: int = 5) -> list[list[ShapReason]]:
        """Return top-K SHAP TreeExplainer reasons per row in explicit log-odds units."""
        arr = np.asarray(x, dtype=float)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if self._explainer is None:
            self._explainer = shap.TreeExplainer(self.booster)
        raw_shap = self._explainer.shap_values(arr)
        shap_mat = np.asarray(raw_shap[1] if isinstance(raw_shap, list) else raw_shap, dtype=float)
        cols = self.feature_columns

        results: list[list[ShapReason]] = []
        for row_idx in range(arr.shape[0]):
            row_shap = shap_mat[row_idx]
            order = np.argsort(-np.abs(row_shap))[:top_k]
            reasons: list[ShapReason] = []
            for feat_idx in order:
                feat = cols[int(feat_idx)]
                raw_val = arr[row_idx, int(feat_idx)]
                val = None if np.isnan(raw_val) else float(raw_val)
                contrib = float(row_shap[int(feat_idx)])
                direction = "increases_risk" if contrib >= 0.0 else "decreases_risk"
                reasons.append(
                    ShapReason(
                        feature=feat,
                        value=val,
                        contribution=contrib,
                        unit="log-odds",
                        direction=direction,
                        text=format_reason_text(feat, val, contrib),
                    )
                )
            results.append(reasons)
        return results


def _compute_p1_p99_bounds(train_df: pd.DataFrame) -> dict[str, list[float]]:
    bounds: dict[str, list[float]] = {}
    for col in FEATURE_COLUMNS:
        vals = train_df[col].dropna().to_numpy(dtype=float)
        if len(vals) == 0:
            bounds[col] = [0.0, 0.0]
        else:
            p1, p99 = np.percentile(vals, [1, 99])
            bounds[col] = [round(float(p1), 6), round(float(p99), 6)]
    return bounds


def export_native_bundle(
    model: PooledOofCalibratedLgbm,
    train_df: pd.DataFrame,
    out_dir: Path,
    model_version: str = DEFAULT_MODEL_VERSION,
    data_cutoff: str = DEFAULT_DATA_CUTOFF,
) -> Path:
    """Save native LightGBM Booster (model.txt) and metadata.json (no pickle)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    model_txt = out_dir / "model.txt"
    model.classifier.booster_.save_model(str(model_txt))

    cal_meta: dict[str, float] | None = None
    if model._platt is not None:
        cal_meta = {
            "coef": float(model._platt.coef_[0][0]),
            "intercept": float(model._platt.intercept_[0]),
        }

    metadata: dict[str, Any] = {
        "schema_version": "1.0",
        "artifact_format": "lightgbm_native_txt_plus_json",
        "model_version": model_version,
        "feature_columns": list(FEATURE_COLUMNS),
        "sigmoid_calibrator": cal_meta,
        "feature_bounds_p1_p99": _compute_p1_p99_bounds(train_df),
        "training_window": {
            "train_start": str(train_df["week_start"].min()),
            "train_end": str(train_df["week_start"].max()),
            "label_horizon_weeks": 4,
            "max_label_window_end": str(train_df["week_start"].max() + timedelta(weeks=5)),
            "data_cutoff": data_cutoff,
            "n_rows": int(len(train_df)),
        },
        "holdout_status": "spent_excluded_from_training",
        "created_at": datetime.now(UTC).isoformat(),
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train and export native LightGBM v2 bundle.")
    parser.add_argument(
        "--features-path", type=Path, default=Path("data/features/family_week_features.parquet")
    )
    parser.add_argument(
        "--labels-path", type=Path, default=Path("data/features/family_week_labels.parquet")
    )
    parser.add_argument("--out-dir", type=Path, default=Path("data/models") / DEFAULT_MODEL_VERSION)
    parser.add_argument("--data-cutoff", type=str, default=DEFAULT_DATA_CUTOFF)
    parser.add_argument("--model-version", type=str, default=DEFAULT_MODEL_VERSION)
    args = parser.parse_args(argv)

    df, _ = load_modeling_dataset(args.features_path, args.labels_path)
    cutoff_date = date.fromisoformat(args.data_cutoff)
    train_df = select_training_rows(df, data_cutoff=cutoff_date, horizon_weeks=4)

    # Reuse Phase 2 validation-tuned hyperparams if present; never re-tune on holdout.
    params = dict(DEFAULT_LGBM_PARAMS)
    v1_pkl = Path("data/models/lgbm_production.pkl")
    if v1_pkl.is_file():
        with v1_pkl.open("rb") as f:
            params = dict(pickle.load(f)["params"])

    model = PooledOofCalibratedLgbm(params=params, method="sigmoid", n_oof_folds=4, gap_weeks=5)
    model.fit(train_df, train_df["y_4w"].to_numpy(dtype=int))

    export_native_bundle(
        model=model,
        train_df=train_df,
        out_dir=args.out_dir,
        model_version=args.model_version,
        data_cutoff=args.data_cutoff,
    )
    print(
        f"Exported native bundle to {args.out_dir} ({len(train_df):,} rows <= {args.data_cutoff})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
