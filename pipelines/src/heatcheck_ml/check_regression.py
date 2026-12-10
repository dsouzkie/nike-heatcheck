"""Deterministic CI metric regression gate against metrics/baseline.json v2 (ADR-0012)."""

from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from heatcheck_ml.features import FEATURE_COLUMNS
from heatcheck_ml.metrics import (
    compute_classification_metrics,
    compute_lead_time_top_k,
)
from heatcheck_ml.train import PooledOofCalibratedLgbm


def run_deterministic_ci_benchmark(seed: int = 42) -> dict[str, float]:
    """Run pooled-OOF LightGBM on a deterministic benchmark (raw_score rank, cal_prob Brier)."""
    rng = np.random.default_rng(seed)
    n_weeks = 30
    n_families = 60
    start = date(2020, 1, 6)

    rows: list[dict[str, Any]] = []
    true_onsets: list[tuple[str, date]] = []
    for w_idx in range(n_weeks):
        wk = start + timedelta(weeks=w_idx)
        for f_idx in range(n_families):
            fam = f"F{f_idx:03d}"
            vel = float(rng.uniform(0.4, 1.4))
            var_g = float(rng.uniform(-0.2, 0.8))
            peer_md = float(rng.uniform(0.0, 0.5))
            pi_w = float(rng.uniform(0.86, 1.04))
            logit = -2.2 + 2.2 * (0.85 - vel) + 1.5 * var_g + 1.4 * peer_md - 1.2 * (pi_w - 0.95)
            prob = 1.0 / (1.0 + float(np.exp(-logit)))
            y = int(rng.uniform() < prob)

            row: dict[str, Any] = {col: float(rng.normal(0.0, 1.0)) for col in FEATURE_COLUMNS}
            row["velocity_ratio"] = vel
            row["variant_growth_4w"] = var_g
            row["peer_markdown_rate"] = peer_md
            row["pi_w"] = pi_w
            row["family_id"] = fam
            row["week_start"] = wk
            row["y_4w"] = y
            rows.append(row)
            if y == 1 and w_idx >= 18:
                true_onsets.append((fam, wk + timedelta(weeks=2)))

    df = pd.DataFrame(rows)
    weeks = sorted(df["week_start"].unique())
    tr = df[df["week_start"].isin(weeks[:22])]
    ev = df[df["week_start"].isin(weeks[27:])]

    model = PooledOofCalibratedLgbm(
        params={"n_estimators": 80, "num_leaves": 15, "random_state": seed},
        method="sigmoid",
        n_oof_folds=3,
        gap_weeks=3,
    )
    model.fit(tr, tr["y_4w"].to_numpy(dtype=int))

    # ADR-0011: raw_score for ranking + top-K flagging; calibrated_prob for Brier
    raw_scores = model.predict_raw_proba(ev)
    cal_probs = model.predict_proba(ev)

    rank_m = compute_classification_metrics(
        y_true=ev["y_4w"].to_numpy(dtype=int),
        y_score=raw_scores,
        weeks=ev["week_start"].to_numpy(),
        capacities=(10,),
        primary_k=10,
        n_bootstrap=0,
        seed=seed,
    )
    cal_m = compute_classification_metrics(
        y_true=ev["y_4w"].to_numpy(dtype=int),
        y_score=cal_probs,
        weeks=ev["week_start"].to_numpy(),
        capacities=(10,),
        primary_k=10,
        n_bootstrap=0,
        seed=seed,
    )
    lt = compute_lead_time_top_k(
        family_ids=ev["family_id"].to_numpy(),
        weeks=ev["week_start"].to_numpy(),
        y_score=raw_scores,
        y_true=ev["y_4w"].to_numpy(dtype=int),
        true_onsets=true_onsets,
        top_k=10,
        horizon_weeks=4,
    )
    med_lt = lt["median_lead_time_weeks"]
    return {
        "pr_auc": round(float(rank_m["pr_auc"]), 4),
        "precision_at_k": round(float(rank_m["precision_at_k"][10]), 4),
        "brier_score": round(float(cal_m["brier_score"]), 4),
        "median_lead_time_weeks": round(float(med_lt), 2) if med_lt is not None else 0.0,
    }


def check_regression(baseline_path: Path) -> tuple[bool, list[str]]:
    """Compare current CI benchmark metrics against committed baseline.json tolerances."""
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    ref = baseline["ci_benchmark"]
    tol = baseline["ci_tolerances"]
    cur = run_deterministic_ci_benchmark()

    failures: list[str] = []
    if cur["pr_auc"] < ref["pr_auc"] - tol["pr_auc_max_drop"]:
        failures.append(
            f"PR-AUC regressed: {cur['pr_auc']} < {ref['pr_auc']} - {tol['pr_auc_max_drop']}"
        )
    if cur["precision_at_k"] < ref["precision_at_k"] - tol["precision_at_k_max_drop"]:
        failures.append(
            f"Precision@K regressed: {cur['precision_at_k']} < "
            f"{ref['precision_at_k']} - {tol['precision_at_k_max_drop']}"
        )
    if cur["median_lead_time_weeks"] < (
        ref["median_lead_time_weeks"] - tol["median_lead_time_max_drop"]
    ):
        failures.append(
            f"Median lead time regressed: {cur['median_lead_time_weeks']} < "
            f"{ref['median_lead_time_weeks']} - {tol['median_lead_time_max_drop']}"
        )
    if cur["brier_score"] > ref["brier_score"] + tol["brier_max_increase"]:
        failures.append(
            f"Brier score regressed: {cur['brier_score']} > "
            f"{ref['brier_score']} + {tol['brier_max_increase']}"
        )
    return (len(failures) == 0, failures)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run CI metric regression gate.")
    parser.add_argument("--baseline", type=Path, default=Path("metrics/baseline.json"))
    args = parser.parse_args(argv)

    ok, failures = check_regression(args.baseline)
    if not ok:
        for msg in failures:
            print(f"REGRESSION: {msg}")
        return 1
    print("Metric regression gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
