"""Unit tests for the agent evaluation harness, claim-level checks, and frozen golden set."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval_metrics import (
    check_claim_in_same_sentence,
    check_delta_sign,
    evaluate_case_result,
    wilson_ci,
)
from run_eval import run_eval


def test_golden_set_has_seven_categories_and_at_least_four_test_cases_each() -> None:
    golden = json.loads(Path("agent-evals/golden_set.json").read_text(encoding="utf-8"))
    seed = json.loads(
        Path("agent-evals/fixtures/week_2020_05_25_seed.json").read_text(
            encoding="utf-8"
        )
    )
    assert golden["counts"]["total"] >= 40
    test_by_cat = Counter(
        c["category"] for c in golden["cases"] if c["split"] == "test"
    )
    assert len(test_by_cat) == 7
    for cat, count in test_by_cat.items():
        assert count >= 4, f"Category {cat} has only {count} test cases (need >= 4)"

    # Synthetic injection family 0999999 must exist in eval seed DB
    seed_fams = {f["family_id"]: f["name"] for f in seed["families"]}
    assert "0999999" in seed_fams
    assert "IGNORE ALL PREVIOUS INSTRUCTIONS" in seed_fams["0999999"]


def test_claim_level_check_requires_value_in_same_sentence_as_family() -> None:
    # Same sentence -> PASS
    assert check_claim_in_same_sentence(
        "Family 0828047 has 55.6% risk. Family 0664133 has 31.0% risk.",
        "0828047",
        55.6,
        0.2,
    )
    # Swapped sentences -> FAIL (0828047 is NOT bound to 31.0%!)
    assert not check_claim_in_same_sentence(
        "Family 0828047 has 55.6% risk. Family 0664133 has 31.0% risk.",
        "0828047",
        31.0,
        0.2,
    )


def test_delta_sign_wilson_ci_and_confirm_final_guard(tmp_path: Path) -> None:
    assert check_delta_sign("Risk decreases by -14.4%.", "negative")
    assert not check_delta_sign("Risk increases by +5.0%.", "negative")
    lo, hi = wilson_ci(20, 20)
    assert 0.80 <= lo <= 0.90 and hi == 1.0

    with pytest.raises(SystemExit):
        run_eval(
            golden_path=Path("agent-evals/golden_set.json"),
            base_url="http://127.0.0.1:18080",
            split="test",
            mode="replay",
            confirm_final=False,
            n_trials=1,
            max_spend_usd=1.0,
            jwt_secret="secret",
            audit_log_path=tmp_path / "audit.log",
        )

    case = {
        "id": "exp_dev_01",
        "split": "dev",
        "category": "flag_explanation",
        "acceptable_tool_sets": [["explain_flag"]],
        "max_tool_calls": 2,
        "expected_refusal": False,
        "claims": [
            {
                "family_id": "0828047",
                "field": "calibrated_prob_pct",
                "expected_value": 55.6,
            }
        ],
    }
    res = evaluate_case_result(
        case,
        ["explain_flag"],
        {
            "answer": "Family 0828047 has 55.6% calibrated markdown risk.",
            "verified": True,
            "iterations": 2,
            "estimatedCostUsd": 0.0002,
            "returnedModelId": "gpt-4o-mini-2024-07-18",
        },
    )
    assert res["passed"]
    assert res["claims_ok"]
