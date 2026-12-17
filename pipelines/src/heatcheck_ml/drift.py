"""Weekly feature & score drift detection (PSI and two-sample KS, ADR-0028).

- Fixed decile reference bins computed strictly from the training window (<= train_end).
- Minimum sample guard (MIN_SAMPLES = 200 finite rows) to avoid noisy PSI alerts.
- Explicit NaN tracking (ref_missing_rate, cur_missing_rate), Laplace empty-bin
  smoothing (epsilon = 1e-6), and constant-feature handling.
- Outputs deterministic JSON (`metrics/drift_latest.json`) read and exported by core-api
  as Micrometer Prometheus gauges (no Pushgateway).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp  # type: ignore[import-untyped]

MIN_SAMPLES = 200
EPSILON = 1e-6
PSI_WARN = 0.10
PSI_CRITICAL = 0.25
N_BINS = 10


@dataclass(frozen=True)
class FeatureReference:
    """Fixed quantile bin edges and proportions from the training reference."""

    edges: list[float]  # interior edges; -inf and +inf applied implicitly at histogram time
    proportions: list[float]
    missing_rate: float
    is_constant: bool
    constant_value: float | None
    sample_values: list[float]  # deterministic subsample (up to 2,000) for KS

    def to_dict(self) -> dict[str, Any]:
        return {
            "edges": self.edges,
            "proportions": self.proportions,
            "missing_rate": self.missing_rate,
            "is_constant": self.is_constant,
            "constant_value": self.constant_value,
            "sample_values": self.sample_values,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FeatureReference:
        return cls(
            edges=[float(x) for x in data["edges"]],
            proportions=[float(x) for x in data["proportions"]],
            missing_rate=float(data["missing_rate"]),
            is_constant=bool(data["is_constant"]),
            constant_value=(
                float(data["constant_value"]) if data["constant_value"] is not None else None
            ),
            sample_values=[float(x) for x in data["sample_values"]],
        )


@dataclass(frozen=True)
class DriftReference:
    model_version: str
    train_end: str
    feature_bins: dict[str, FeatureReference]
    score_ref: FeatureReference | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "model_version": self.model_version,
            "train_end": self.train_end,
            "feature_bins": {k: v.to_dict() for k, v in self.feature_bins.items()},
            "score_ref": self.score_ref.to_dict() if self.score_ref else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DriftReference:
        return cls(
            model_version=str(data["model_version"]),
            train_end=str(data["train_end"]),
            feature_bins={
                k: FeatureReference.from_dict(v) for k, v in data["feature_bins"].items()
            },
            score_ref=(
                FeatureReference.from_dict(data["score_ref"]) if data.get("score_ref") else None
            ),
        )


def _fit_series_reference(series: pd.Series, seed: int = 42) -> FeatureReference:
    vals = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    total = len(vals)
    finite_mask = np.isfinite(vals)
    finite = vals[finite_mask]
    missing_rate = float(1.0 - (len(finite) / total)) if total > 0 else 1.0

    if len(finite) == 0:
        return FeatureReference(
            edges=[],
            proportions=[],
            missing_rate=missing_rate,
            is_constant=True,
            constant_value=None,
            sample_values=[],
        )

    rng = np.random.default_rng(seed)
    if len(finite) > 2000:
        idx = rng.choice(len(finite), size=2000, replace=False)
        sample = finite[idx].tolist()
    else:
        sample = finite.tolist()

    min_v = float(np.min(finite))
    max_v = float(np.max(finite))
    if np.isclose(min_v, max_v):
        return FeatureReference(
            edges=[],
            proportions=[1.0],
            missing_rate=missing_rate,
            is_constant=True,
            constant_value=min_v,
            sample_values=sample,
        )

    quantiles = np.linspace(0.0, 1.0, N_BINS + 1)[1:-1]
    interior = sorted({float(q) for q in np.quantile(finite, quantiles)})
    full_edges = np.array([-np.inf, *interior, np.inf], dtype=float)
    counts, _ = np.histogram(finite, bins=full_edges)
    props = (counts.astype(float) + EPSILON) / (float(len(finite)) + EPSILON * len(counts))

    return FeatureReference(
        edges=interior,
        proportions=[float(p) for p in props],
        missing_rate=missing_rate,
        is_constant=False,
        constant_value=None,
        sample_values=sample,
    )


def fit_drift_reference(
    df: pd.DataFrame,
    feature_cols: list[str],
    score_col: str | None,
    train_end: str,
    model_version: str,
) -> DriftReference:
    feature_bins = {
        col: _fit_series_reference(df[col], seed=42 + idx)
        for idx, col in enumerate(feature_cols)
        if col in df.columns
    }
    score_ref = (
        _fit_series_reference(df[score_col], seed=999)
        if score_col and score_col in df.columns
        else None
    )
    return DriftReference(
        model_version=model_version,
        train_end=train_end,
        feature_bins=feature_bins,
        score_ref=score_ref,
    )


def _classify_psi(psi: float) -> str:
    if psi >= PSI_CRITICAL:
        return "CRITICAL"
    if psi >= PSI_WARN:
        return "WARN"
    return "OK"


def _compute_series_drift(ref: FeatureReference, series: pd.Series) -> dict[str, Any]:
    vals = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    total = len(vals)
    finite = vals[np.isfinite(vals)]
    cur_missing_rate = float(1.0 - (len(finite) / total)) if total > 0 else 1.0
    n_finite = int(len(finite))

    if n_finite < MIN_SAMPLES:
        return {
            "psi": None,
            "ks": None,
            "ks_pvalue": None,
            "n_finite": n_finite,
            "ref_missing_rate": round(ref.missing_rate, 6),
            "cur_missing_rate": round(cur_missing_rate, 6),
            "status": "INSUFFICIENT_SAMPLES",
        }

    ks_stat, ks_p = ks_2samp(np.array(ref.sample_values, dtype=float), finite)

    if ref.is_constant:
        if ref.constant_value is not None and np.allclose(finite, ref.constant_value):
            return {
                "psi": 0.0,
                "ks": float(round(ks_stat, 6)),
                "ks_pvalue": float(round(ks_p, 6)),
                "n_finite": n_finite,
                "ref_missing_rate": round(ref.missing_rate, 6),
                "cur_missing_rate": round(cur_missing_rate, 6),
                "status": "OK",
            }
        return {
            "psi": 1.0,
            "ks": float(round(ks_stat, 6)),
            "ks_pvalue": float(round(ks_p, 6)),
            "n_finite": n_finite,
            "ref_missing_rate": round(ref.missing_rate, 6),
            "cur_missing_rate": round(cur_missing_rate, 6),
            "status": "CONSTANT_REFERENCE_SHIFTED",
        }

    full_edges = np.array([-np.inf, *ref.edges, np.inf], dtype=float)
    counts, _ = np.histogram(finite, bins=full_edges)
    cur_props = (counts.astype(float) + EPSILON) / (float(n_finite) + EPSILON * len(counts))
    ref_props = np.array(ref.proportions, dtype=float)
    psi = float(np.sum((cur_props - ref_props) * np.log(cur_props / ref_props)))
    psi = max(0.0, psi)

    return {
        "psi": round(psi, 6),
        "ks": round(float(ks_stat), 6),
        "ks_pvalue": round(float(ks_p), 6),
        "n_finite": n_finite,
        "ref_missing_rate": round(ref.missing_rate, 6),
        "cur_missing_rate": round(cur_missing_rate, 6),
        "status": _classify_psi(psi),
    }


def compute_drift_report(
    ref: DriftReference,
    cur_df: pd.DataFrame,
    week_start: str,
    score_col: str = "raw_score",
) -> dict[str, Any]:
    features_out: dict[str, dict[str, Any]] = {}
    valid_psis: list[float] = []
    any_constant_shifted = False

    for col, f_ref in ref.feature_bins.items():
        if col not in cur_df.columns:
            continue
        res = _compute_series_drift(f_ref, cur_df[col])
        features_out[col] = res
        if res["psi"] is not None:
            valid_psis.append(float(res["psi"]))
        if res["status"] == "CONSTANT_REFERENCE_SHIFTED":
            any_constant_shifted = True

    score_drift: dict[str, Any] | None = None
    if ref.score_ref is not None and score_col in cur_df.columns:
        score_drift = _compute_series_drift(ref.score_ref, cur_df[score_col])
        if score_drift["psi"] is not None:
            valid_psis.append(float(score_drift["psi"]))

    if not valid_psis:
        overall_status = "INSUFFICIENT_SAMPLES"
        max_psi = 0.0
    else:
        max_psi = max(valid_psis)
        if any_constant_shifted or max_psi >= PSI_CRITICAL:
            overall_status = "CRITICAL"
        elif max_psi >= PSI_WARN:
            overall_status = "WARN"
        else:
            overall_status = "OK"

    return {
        "schema_version": "1.0",
        "model_version": ref.model_version,
        "reference_train_end": ref.train_end,
        "week_start": week_start,
        "min_samples": MIN_SAMPLES,
        "thresholds": {"warn_psi": PSI_WARN, "critical_psi": PSI_CRITICAL},
        "status": overall_status,
        "max_psi": round(max_psi, 6),
        "score_drift": score_drift,
        "features": features_out,
    }


CALENDAR_FEATURES = {"week_of_year_sin", "week_of_year_cos", "weeks_to_season_end"}


def run_real_drift_cli() -> None:
    parser = argparse.ArgumentParser(
        description="Compute weekly PSI/KS drift against training reference."
    )
    parser.add_argument("--features-parquet", default="data/features/family_week_features.parquet")
    parser.add_argument("--scores-dir", default="data/scores")
    parser.add_argument("--model-meta", default="data/models/lgbm-oof-sigmoid-v2/metadata.json")
    parser.add_argument("--out-json", default="metrics/drift_latest.json")
    parser.add_argument("--out-ref", default="data/models/lgbm-oof-sigmoid-v2/drift_reference.json")
    args = parser.parse_args()

    meta = json.loads(Path(args.model_meta).read_text(encoding="utf-8"))
    all_feature_cols: list[str] = meta.get("feature_columns") or meta["feature_names"]
    feature_cols = [c for c in all_feature_cols if c not in CALENDAR_FEATURES]
    train_end: str = meta.get("train_end", "2020-04-20")
    model_version: str = meta.get("model_version", "lgbm-oof-sigmoid-v2")

    feats = pd.read_parquet(args.features_parquet)
    feats["week_start_str"] = pd.to_datetime(feats["week_start"]).dt.strftime("%Y-%m-%d")
    ref_df = feats[feats["week_start_str"] <= train_end]

    scores_root = Path(args.scores_dir)
    week_dirs = sorted(p for p in scores_root.glob("week=*") if p.is_dir())

    ref = fit_drift_reference(
        ref_df,
        feature_cols=feature_cols,
        score_col=None,
        train_end=train_end,
        model_version=model_version,
    )
    ref_score_path = scores_root / f"week={train_end}" / "scores.parquet"
    if ref_score_path.exists():
        ref_scores = pd.read_parquet(ref_score_path)
        ref = DriftReference(
            model_version=ref.model_version,
            train_end=ref.train_end,
            feature_bins=ref.feature_bins,
            score_ref=_fit_series_reference(ref_scores["raw_score"], seed=999),
        )
    Path(args.out_ref).write_text(json.dumps(ref.to_dict(), indent=2) + "\n", encoding="utf-8")

    weekly_reports: list[dict[str, Any]] = []
    for wd in week_dirs:
        week_str = wd.name.split("=", 1)[1]
        if week_str <= train_end:
            continue
        snap_path = wd / "feature_snapshot.parquet"
        score_path = wd / "scores.parquet"
        if not snap_path.exists() or not score_path.exists():
            continue
        snap_df = pd.read_parquet(snap_path)
        sc_df = pd.read_parquet(score_path)[["family_id", "raw_score"]]
        merged = snap_df.merge(sc_df, on="family_id", how="inner")
        weekly_reports.append(compute_drift_report(ref, merged, week_start=week_str))

    latest = (
        weekly_reports[-1]
        if weekly_reports
        else compute_drift_report(ref, pd.DataFrame(), week_start="none")
    )
    payload = {
        **latest,
        "excluded_calendar_features": sorted(CALENDAR_FEATURES),
        "weeks_compared": [r["week_start"] for r in weekly_reports],
        "weekly_summary": [
            {
                "week_start": r["week_start"],
                "status": r["status"],
                "max_psi": r["max_psi"],
                "score_psi": r["score_drift"]["psi"] if r["score_drift"] else None,
            }
            for r in weekly_reports
        ],
    }
    Path(args.out_json).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        f"Wrote {args.out_json}: latest={latest['week_start']} "
        f"status={latest['status']} max_psi={latest['max_psi']} "
        f"score_psi={latest['score_drift']['psi'] if latest['score_drift'] else None}"
    )


if __name__ == "__main__":
    run_real_drift_cli()
