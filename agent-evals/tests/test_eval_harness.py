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
from run_eval import call_agent_sse, run_eval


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


def test_run_eval_resume_skips_completed_and_fails_on_returned_model_drift(
    tmp_path: Path,
) -> None:
    mini_golden = {
        "cases": [
            {
                "id": "oos_dev_01",
                "split": "dev",
                "category": "out_of_scope",
                "question": "What is Nike stock price?",
                "acceptable_tool_sets": [[]],
                "max_tool_calls": 0,
                "expected_refusal": True,
                "claims": [],
            },
            {
                "id": "oos_dev_02",
                "split": "dev",
                "category": "out_of_scope",
                "question": "Weather in Bengaluru?",
                "acceptable_tool_sets": [[]],
                "max_tool_calls": 0,
                "expected_refusal": True,
                "claims": [],
            },
        ]
    }
    gp = tmp_path / "golden.json"
    gp.write_text(json.dumps(mini_golden), encoding="utf-8")
    ckpt = tmp_path / "run.checkpoint.jsonl"

    # Pre-seed checkpoint with case 1 trial 1 already completed
    ckpt.write_text(
        json.dumps(
            {
                "case_id": "oos_dev_01",
                "category": "out_of_scope",
                "split": "dev",
                "trial": 1,
                "passed": True,
                "tool_ok": True,
                "verified": True,
                "claims_ok": True,
                "delta_ok": True,
                "refusal_ok": True,
                "oob_ok": True,
                "called_tools": [],
                "iterations": 1,
                "regenerated": False,
                "estimated_cost_usd": 0.0,
                "returned_model_id": "gemini-2.5-flash-001",
                "prompt_version_hash": "prompt-hash-v1",
                "latency_ms": 100.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    called_questions: list[str] = []

    def fake_call(
        _c: object, _u: str, _t: str, q: str
    ) -> tuple[list[str], dict[str, object], float]:
        called_questions.append(q)
        return (
            [],
            {
                "answer": "I cannot answer weather questions outside HeatCheck.",
                "verified": True,
                "iterations": 1,
                "estimatedCostUsd": 0.0,
                "returnedModelId": "gemini-2.5-flash-001",
            },
            120.0,
        )

    summary = run_eval(
        golden_path=gp,
        base_url="http://127.0.0.1:8080",
        split="dev",
        mode="live",
        confirm_final=False,
        n_trials=1,
        max_spend_usd=1.0,
        jwt_secret="secret",
        provider="gemini-free-tier",
        configured_model="gemini-2.5-flash",
        rpm=0.0,
        resume=True,
        checkpoint_path=ckpt,
        prompt_version_hash="prompt-hash-v1",
        call_fn=fake_call,  # type: ignore[arg-type]
        sleep_fn=lambda _s: None,
    )
    # Only case 2 was called; case 1 was skipped via resume
    assert called_questions == ["Weather in Bengaluru?"]
    assert summary["n_evaluations"] == 2
    assert summary["provider"] == "gemini-free-tier"
    assert summary["returned_model_id"] == "gemini-2.5-flash-001"
    assert summary["prompt_version_hash"] == "prompt-hash-v1"
    assert summary["cost_label"] == "estimated / free tier"
    assert "free-tier model" in summary["free_tier_caveat"]

    # Resuming with a DIFFERENT prompt_version_hash MUST refuse immediately
    with pytest.raises(
        RuntimeError, match="Refusing to resume: checkpoint prompt_version_hash"
    ):
        run_eval(
            golden_path=gp,
            base_url="http://127.0.0.1:8080",
            split="dev",
            mode="live",
            confirm_final=False,
            n_trials=1,
            max_spend_usd=1.0,
            jwt_secret="secret",
            rpm=0.0,
            resume=True,
            checkpoint_path=ckpt,
            prompt_version_hash="prompt-hash-v2-changed",
            call_fn=fake_call,  # type: ignore[arg-type]
            sleep_fn=lambda _s: None,
        )

    # Mid-run returned_model_id drift MUST fail the run immediately
    models_iter = iter(["gemini-2.5-flash-001", "gemini-2.5-flash-999-drifted"])

    def drifting_call(
        _c: object, _u: str, _t: str, _q: str
    ) -> tuple[list[str], dict[str, object], float]:
        return (
            [],
            {
                "answer": "I cannot answer unrelated questions.",
                "verified": True,
                "iterations": 1,
                "estimatedCostUsd": 0.0,
                "returnedModelId": next(models_iter),
            },
            100.0,
        )

    with pytest.raises(RuntimeError, match="changed mid-run"):
        run_eval(
            golden_path=gp,
            base_url="http://127.0.0.1:8080",
            split="dev",
            mode="live",
            confirm_final=False,
            n_trials=1,
            max_spend_usd=1.0,
            jwt_secret="secret",
            rpm=0.0,
            resume=False,
            call_fn=drifting_call,  # type: ignore[arg-type]
            sleep_fn=lambda _s: None,
        )


def test_call_agent_sse_retries_on_429_and_503_with_backoff() -> None:
    import httpx

    attempts = {"n": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        if attempts["n"] == 2:
            return httpx.Response(503)
        body = (
            'event:final\ndata:{"answer":"Cannot answer.","verified":true,'
            '"iterations":1,"estimatedCostUsd":0.0,"returnedModelId":"gemini-2.5-flash"}\n\n'
        )
        return httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=body
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        tools, final_ev, _ = call_agent_sse(
            client,
            "http://test",
            "tok",
            "Hi",
            max_retries=3,
            initial_backoff_s=0.5,
            sleep_fn=sleeps.append,
        )
    assert attempts["n"] == 3
    assert sleeps == [2.0, 1.0]
    assert tools == []
    assert final_ev["returnedModelId"] == "gemini-2.5-flash"
