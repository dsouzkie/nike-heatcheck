"""Self-contained native LightGBM + JSON model loader and snapshot reader (ADR-0014/0015)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import lightgbm as lgb
import numpy as np
import shap

FEATURE_LABELS: dict[str, tuple[str, str]] = {
    "units_w": ("Weekly units sold", "count"),
    "units_4w": ("4-week units sold", "count"),
    "units_8w": ("8-week units sold", "count"),
    "velocity_ratio": ("4-week sales velocity ratio", "ratio"),
    "velocity_decay": ("6-week log-sales slope", "float"),
    "weeks_since_first_sale": ("Family age (weeks)", "count"),
    "weeks_since_peak": ("Weeks since sales peak", "count"),
    "share_of_lifetime_sales_so_far": ("Share of lifetime sales in last 4w", "pct"),
    "new_buyer_ratio": ("New-buyer share", "pct"),
    "repeat_buyer_ratio": ("Repeat-buyer share", "pct"),
    "new_buyer_ratio_change_4w": ("4-week change in new-buyer share", "signed_pct"),
    "active_variants": ("Active variants (4w)", "count"),
    "variant_growth_4w": ("4-week variant growth", "signed_pct"),
    "top_variant_share": ("Variant concentration (HHI)", "float"),
    "variant_new_count": ("New variants launched (4w)", "count"),
    "price_dispersion_4w": ("4-week price dispersion (CV)", "float"),
    "pi_w": ("Market-adjusted price index", "ratio"),
    "pi_lag_1": ("Price index (1w lag)", "ratio"),
    "pi_lag_2": ("Price index (2w lag)", "ratio"),
    "pi_lag_4": ("Price index (4w lag)", "ratio"),
    "min_pi_4w": ("4-week minimum price index", "ratio"),
    "peer_markdown_rate": ("Peer category markdown rate", "pct"),
    "online_share": ("Online sales share", "pct"),
    "online_share_change_4w": ("4-week change in online share", "signed_pct"),
    "avg_customer_age": ("Average buyer age", "float"),
    "buyer_count_4w": ("Distinct buyers (4w)", "count"),
    "week_of_year_sin": ("Calendar seasonality (sin)", "float"),
    "week_of_year_cos": ("Calendar seasonality (cos)", "float"),
    "weeks_to_season_end": ("Weeks to season end", "count"),
}


def _logit(p: np.ndarray) -> np.ndarray:
    clipped = np.clip(np.asarray(p, dtype=float), 1e-5, 1.0 - 1e-5)
    return np.asarray(np.log(clipped / (1.0 - clipped)), dtype=float)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return np.asarray(1.0 / (1.0 + np.exp(-np.clip(x, -50.0, 50.0))), dtype=float)


def _format_value(val: float | None, kind: str) -> str:
    if val is None or math.isnan(val):
        return "missing"
    if kind == "count":
        return f"{val:.0f}"
    if kind == "ratio":
        return f"{val:.2f}x"
    if kind == "pct":
        return f"{val * 100:.0f}%"
    if kind == "signed_pct":
        return f"{val * 100:+.0f}%"
    return f"{val:.2f}"


def format_reason_text(feature: str, value: float | None, shap_log_odds: float) -> str:
    label, kind = FEATURE_LABELS.get(feature, (feature, "float"))
    return f"{label}: {_format_value(value, kind)} ({shap_log_odds:+.2f} log-odds)"


@dataclass
class ServingModel:
    """Loaded native LightGBM Booster + JSON metadata (zero pickle)."""

    booster: lgb.Booster
    metadata: dict[str, Any]
    _explainer: shap.TreeExplainer | None = None

    @property
    def model_version(self) -> str:
        return str(self.metadata["model_version"])

    @property
    def artifact_format(self) -> str:
        return str(self.metadata.get("artifact_format", "lightgbm_native_txt_plus_json"))

    @property
    def feature_columns(self) -> tuple[str, ...]:
        return tuple(str(c) for c in self.metadata["feature_columns"])

    @property
    def bounds_p1_p99(self) -> dict[str, tuple[float, float]]:
        raw = self.metadata["feature_bounds_p1_p99"]
        return {str(k): (float(v[0]), float(v[1])) for k, v in raw.items()}

    @classmethod
    def load(cls, model_dir: Path) -> ServingModel:
        model_txt = model_dir / "model.txt"
        meta_json = model_dir / "metadata.json"
        if not model_txt.is_file() or not meta_json.is_file():
            raise FileNotFoundError(f"Expected native model.txt and metadata.json in '{model_dir}'")
        booster = lgb.Booster(model_file=str(model_txt))
        metadata = json.loads(meta_json.read_text(encoding="utf-8"))
        return cls(booster=booster, metadata=metadata)

    def dict_to_vector(self, features: dict[str, float | None]) -> np.ndarray:
        vals = [
            np.nan if features.get(col) is None else float(features[col])  # type: ignore[arg-type]
            for col in self.feature_columns
        ]
        return np.asarray(vals, dtype=float)

    def score_matrix(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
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

    def explain_vector(self, vec: np.ndarray, top_k: int = 5) -> list[dict[str, Any]]:
        arr = np.asarray(vec, dtype=float).reshape(1, -1)
        if self._explainer is None:
            self._explainer = shap.TreeExplainer(self.booster)
        raw_shap = self._explainer.shap_values(arr)
        shap_mat = np.asarray(raw_shap[1] if isinstance(raw_shap, list) else raw_shap, dtype=float)
        row_shap = shap_mat[0]
        order = np.argsort(-np.abs(row_shap))[:top_k]
        cols = self.feature_columns

        reasons: list[dict[str, Any]] = []
        for idx in order:
            feat = cols[int(idx)]
            raw_val = arr[0, int(idx)]
            val = None if np.isnan(raw_val) else float(raw_val)
            contrib = float(row_shap[int(idx)])
            reasons.append(
                {
                    "feature": feat,
                    "value": val,
                    "contribution": contrib,
                    "unit": "log-odds",
                    "direction": "increases_risk" if contrib >= 0.0 else "decreases_risk",
                    "text": format_reason_text(feat, val, contrib),
                }
            )
        return reasons


class FeatureSnapshotStore:
    """In-memory lookup over weekly feature_snapshot.parquet files preloaded at startup.

    Loading snapshots into memory at startup eliminates per-request DuckDB connection overhead and
    bind-mount filesystem latency on /explain and /whatif.
    """

    def __init__(self, scores_dir: Path, feature_columns: tuple[str, ...] | None = None) -> None:
        self.scores_dir = scores_dir
        self._cache: dict[str, dict[str, dict[str, float | None]]] = {}
        if feature_columns is not None and scores_dir.is_dir():
            for week_dir in sorted(scores_dir.glob("week=*")):
                snap_path = week_dir / "feature_snapshot.parquet"
                if snap_path.is_file():
                    week = week_dir.name.removeprefix("week=")
                    self._load_week(week, snap_path, feature_columns)

    def _load_week(
        self, week: str, snap_path: Path, feature_columns: tuple[str, ...]
    ) -> dict[str, dict[str, float | None]]:
        col_sql = ", ".join(f'"{c}"' for c in feature_columns)
        con = duckdb.connect()
        try:
            rows = con.execute(
                f"SELECT family_id, {col_sql} FROM read_parquet('{snap_path.as_posix()}')"
            ).fetchall()
        finally:
            con.close()
        week_map: dict[str, dict[str, float | None]] = {}
        for row in rows:
            fam_id = str(row[0])
            week_map[fam_id] = {
                col: (
                    None
                    if val is None or (isinstance(val, float) and math.isnan(val))
                    else float(val)
                )
                for col, val in zip(feature_columns, row[1:], strict=True)
            }
        self._cache[week] = week_map
        return week_map

    def get_features(
        self, family_id: str, week: str, feature_columns: tuple[str, ...]
    ) -> dict[str, float | None] | None:
        week_map = self._cache.get(week)
        if week_map is None:
            snap_path = self.scores_dir / f"week={week}" / "feature_snapshot.parquet"
            if not snap_path.is_file():
                return None
            week_map = self._load_week(week, snap_path, feature_columns)
        return week_map.get(family_id)
