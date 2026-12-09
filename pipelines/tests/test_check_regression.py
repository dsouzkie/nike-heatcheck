from __future__ import annotations

import json
from pathlib import Path

from heatcheck_ml.check_regression import check_regression, run_deterministic_ci_benchmark


def test_ci_regression_gate_passes_on_matching_baseline_and_fails_on_drop(tmp_path: Path) -> None:
    cur = run_deterministic_ci_benchmark()
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(
        json.dumps(
            {
                "ci_benchmark": cur,
                "ci_tolerances": {
                    "pr_auc_max_drop": 0.02,
                    "precision_at_k_max_drop": 0.05,
                    "median_lead_time_max_drop": 0.5,
                    "brier_max_increase": 0.02,
                },
            }
        ),
        encoding="utf-8",
    )
    ok, failures = check_regression(baseline_path)
    assert ok is True
    assert failures == []

    # Deliberately set an impossibly high baseline PR-AUC to verify gate fails
    bad_path = tmp_path / "bad_baseline.json"
    bad_ref = dict(cur)
    bad_ref["pr_auc"] = 0.9999
    bad_path.write_text(
        json.dumps(
            {
                "ci_benchmark": bad_ref,
                "ci_tolerances": {
                    "pr_auc_max_drop": 0.02,
                    "precision_at_k_max_drop": 0.05,
                    "median_lead_time_max_drop": 0.5,
                    "brier_max_increase": 0.02,
                },
            }
        ),
        encoding="utf-8",
    )
    ok_bad, bad_failures = check_regression(bad_path)
    assert ok_bad is False
    assert any("PR-AUC" in msg for msg in bad_failures)
