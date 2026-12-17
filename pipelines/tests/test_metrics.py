from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from heatcheck_ml.metrics import (
    choose_threshold_for_capacity,
    compute_classification_metrics,
    compute_lead_time_metrics,
)


def test_classification_metrics_multi_k_bootstrap_and_base_rate() -> None:
    w0 = date(2020, 1, 6)
    weeks = np.array([w0 + timedelta(weeks=i // 10) for i in range(40)])
    # 4 weeks x 10 families: top 2 scores each week are positive
    y_true = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0] * 4)
    y_score = np.array([0.9, 0.8, 0.4, 0.3, 0.2, 0.1, 0.1, 0.05, 0.05, 0.01] * 4)

    res = compute_classification_metrics(
        y_true=y_true,
        y_score=y_score,
        weeks=weeks,
        capacities=(2, 5),
        primary_k=2,
        n_bootstrap=50,
        seed=42,
    )

    assert res["base_rate"] == pytest.approx(0.2)
    assert res["base_rate_brier"] == pytest.approx(0.16)
    assert res["pr_auc"] == pytest.approx(1.0)
    assert res["precision_at_k"][2] == pytest.approx(1.0)
    assert res["recall_at_k"][2] == pytest.approx(1.0)
    assert res["precision_at_k"][5] == pytest.approx(0.4)
    assert res["recall_at_k"][5] == pytest.approx(1.0)
    assert res["pr_auc_ci95"][0] <= res["pr_auc"] <= res["pr_auc_ci95"][1]


def test_lead_time_first_flag_uses_only_prior_week_t_scores() -> None:
    w0 = date(2020, 1, 6)
    w = lambda idx: w0 + timedelta(weeks=idx)  # noqa: E731

    # Family A has true onset at w(5). Flagged first at w(2) -> lead time = 3 weeks.
    # Family B has true onset at w(5). Flagged only at w(5) (too late!) -> missed!
    # Family C has true onset at w(5). Flagged at w(4) -> lead time = 1 week.
    eval_rows = [
        ("A", w(1), 0.10, 1),
        ("A", w(2), 0.80, 1),  # first flag: 3w ahead
        ("A", w(3), 0.85, 1),
        ("A", w(4), 0.90, 1),
        ("B", w(2), 0.10, 1),
        ("B", w(3), 0.20, 1),
        ("B", w(4), 0.30, 1),
        ("B", w(5), 0.99, 0),  # week of onset itself must NOT count as early warning
        ("C", w(3), 0.20, 1),
        ("C", w(4), 0.75, 1),  # first flag: 1w ahead
        ("D", w(2), 0.95, 0),  # false alarm
    ]
    true_onsets = [("A", w(5)), ("B", w(5)), ("C", w(5))]

    lt = compute_lead_time_metrics(
        family_ids=np.array([r[0] for r in eval_rows]),
        weeks=np.array([r[1] for r in eval_rows]),
        y_score=np.array([r[2] for r in eval_rows]),
        y_true=np.array([r[3] for r in eval_rows]),
        true_onsets=true_onsets,
        threshold=0.70,
        horizon_weeks=4,
    )

    assert lt["total_onsets"] == 3
    assert lt["caught_onsets"] == 2  # A (3w) and C (1w); B missed
    assert lt["median_lead_time_weeks"] == pytest.approx(2.0)  # median of [1, 3]
    assert lt["pct_flagged_ge_2w"] == pytest.approx(1.0 / 3.0)  # only A >= 2w ahead
    assert lt["false_alarms_per_week"] > 0.0


def test_choose_threshold_for_capacity_matches_target_k() -> None:
    w0 = date(2020, 1, 6)
    weeks = np.array([w0 + timedelta(weeks=i // 10) for i in range(30)])
    scores = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05] * 3)
    tau = choose_threshold_for_capacity(scores, weeks, target_k=3)
    flagged_per_week = float(np.sum(scores >= tau)) / 3.0
    assert 2.5 <= flagged_per_week <= 3.5
