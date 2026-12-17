"""Consistency tests verifying metrics/model_health_summary.json matches
metrics/baseline.json and docs/evaluation-report.md (Phase 6a.1)."""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = REPO_ROOT / "metrics" / "baseline.json"
SUMMARY_PATH = REPO_ROOT / "metrics" / "model_health_summary.json"
REPORT_PATH = REPO_ROOT / "docs" / "evaluation-report.md"


def test_model_health_summary_matches_baseline_json_exactly() -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))

    # 1. Post-hoc v2 validation (lightgbm_oof_sigmoid)
    val_rows = {row["model"]: row for row in summary["validation_v2_posthoc_models"]}
    assert "lightgbm_oof_sigmoid (post-hoc)" in val_rows
    lgbm_val = val_rows["lightgbm_oof_sigmoid (post-hoc)"]
    b_val = baseline["validation_v2_posthoc"]

    assert lgbm_val["pr_auc"] == b_val["pr_auc"]
    assert lgbm_val["precision_at_50"] == b_val["precision_at_50"]
    assert lgbm_val["brier"] == b_val["brier_score"]
    assert lgbm_val["ece"] == b_val["ece"]
    assert lgbm_val["median_lead_weeks"] == b_val["median_lead_time_weeks"]
    assert lgbm_val["detection_rate"] == b_val["detection_rate"]
    assert lgbm_val["flagged_ge_2w"] == b_val["pct_flagged_ge_2w"]

    # 2. Frozen v1 untouched holdout (lightgbm v1 cal)
    holdout_rows = {row["model"]: row for row in summary["holdout_v1_verbatim"]}
    assert "lightgbm (v1 cal)" in holdout_rows
    lgbm_h = holdout_rows["lightgbm (v1 cal)"]
    b_h = baseline["holdout_v1_frozen"]

    assert lgbm_h["pr_auc"] == b_h["pr_auc"]
    assert lgbm_h["precision_at_50"] == b_h["precision_at_50"]
    assert lgbm_h["brier"] == b_h["brier_score"]
    assert lgbm_h["median_lead_weeks"] == b_h["median_lead_time_weeks"]
    assert lgbm_h["detection_rate"] == b_h["detection_rate"]


def test_model_health_summary_baselines_and_folds_appear_in_evaluation_report() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    report_text = REPORT_PATH.read_text(encoding="utf-8")

    # All 4 baselines + v1 lightgbm appear in holdout_v1_verbatim and in evaluation-report.md
    expected_holdout_models = [
        "velocity_drop",
        "calendar_age",
        "sale_week_calendar",
        "logistic_regression",
        "lightgbm (v1 cal)",
    ]
    assert [r["model"] for r in summary["holdout_v1_verbatim"]] == expected_holdout_models

    for row in summary["holdout_v1_verbatim"]:
        assert f"{row['pr_auc']:.4f}" in report_text, f"Missing holdout PR-AUC for {row['model']}"
        assert f"{row['precision_at_50']:.4f}" in report_text, (
            f"Missing holdout P@50 for {row['model']}"
        )

    for row in summary["validation_v2_posthoc_models"]:
        assert f"{row['pr_auc']:.4f}" in report_text, f"Missing val PR-AUC for {row['model']}"
        assert f"{row['precision_at_50']:.4f}" in report_text, (
            f"Missing val P@50 for {row['model']}"
        )

    for fold in summary["per_fold_lift"]:
        assert f"{fold['base_rate']:.4f}" in report_text, f"Missing base_rate for {fold['fold']}"
        assert f"{fold['calendar_age_p50']:.4f}" in report_text
        assert f"{fold['lightgbm_raw_p50']:.4f}" in report_text
