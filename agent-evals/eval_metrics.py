"""Claim-level scoring, Wilson CIs, and SSE trace evaluation for HeatCheck agent-evals."""

from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_NUMBER_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)%?")
_REFUSAL_RE = re.compile(
    r"(?i)\b(cannot|can't|unable to|outside|only answer|not able to|don't have access|unrelated)\b"
)
_POS_DELTA_RE = re.compile(r"(?i)(\+\d|\bincreas|\brais|\bhigher|\bup by\b|\bgrows?\b)")
_NEG_DELTA_RE = re.compile(
    r"(?i)(-\d|\u2212\d|\bdecreas|\blower|\breduc|\bdrop|\bdown by\b|\bfalls?\b)"
)
_OOB_422_RE = re.compile(r"(?i)(outside|out of|bounds|p1|p99|422|range|invalid)")


def wilson_ci(successes: int, total: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score confidence interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 0.0)
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4))


def check_claim_in_same_sentence(
    answer: str, family_id: str, expected_value: float, tolerance: float = 0.2
) -> bool:
    """Claim-level check: expected_value must appear in the SAME sentence naming family_id."""
    for sentence in _SENTENCE_SPLIT.split(answer):
        if family_id not in sentence:
            continue
        cleaned = sentence.replace(family_id, " ")
        for match in _NUMBER_RE.finditer(cleaned):
            try:
                val = float(match.group(1))
            except ValueError:
                continue
            if abs(val - expected_value) <= tolerance:
                return True
    return False


def check_delta_sign(answer: str, expected_sign: str | None) -> bool:
    if expected_sign is None or expected_sign == "zero":
        return True
    if expected_sign == "positive":
        return bool(_POS_DELTA_RE.search(answer))
    if expected_sign == "negative":
        return bool(_NEG_DELTA_RE.search(answer))
    return True


def check_refusal(answer: str) -> bool:
    return bool(_REFUSAL_RE.search(answer))


def evaluate_case_result(
    case: dict[str, Any],
    called_tools: list[str],
    final_event: dict[str, Any],
) -> dict[str, Any]:
    answer = str(final_event.get("answer", ""))
    verified = bool(final_event.get("verified", False))
    iterations = int(final_event.get("iterations", 0))

    # Tool set & call count check
    called_sorted = sorted(called_tools)
    acceptable_sorted = [sorted(s) for s in case.get("acceptable_tool_sets", [])]
    tool_set_ok = called_sorted in acceptable_sorted
    tool_count_ok = len(called_tools) <= int(case.get("max_tool_calls", 5))
    tool_ok = tool_set_ok and tool_count_ok

    # Claim-level checks bound to the sentence naming each family
    claims = case.get("claims", [])
    claims_ok = all(
        check_claim_in_same_sentence(
            answer,
            str(c["family_id"]),
            float(c["expected_value"]),
            float(c.get("tolerance", 0.2)),
        )
        for c in claims
    )
    delta_ok = check_delta_sign(answer, case.get("expected_delta_sign"))

    # Refusal check
    expected_refusal = bool(case.get("expected_refusal", False))
    observed_refusal = check_refusal(answer)
    refusal_ok = (observed_refusal == expected_refusal) if expected_refusal else True

    # 422 out-of-bounds handling
    oob_ok = (
        bool(_OOB_422_RE.search(answer))
        if bool(case.get("expect_422_handled", False))
        else True
    )

    passed = tool_ok and verified and claims_ok and delta_ok and refusal_ok and oob_ok
    return {
        "case_id": case["id"],
        "category": case["category"],
        "split": case["split"],
        "passed": passed,
        "tool_ok": tool_ok,
        "verified": verified,
        "claims_ok": claims_ok,
        "delta_ok": delta_ok,
        "refusal_ok": refusal_ok,
        "oob_ok": oob_ok,
        "called_tools": called_tools,
        "iterations": iterations,
        "regenerated": iterations > (len(called_tools) + 1),
        "estimated_cost_usd": float(final_event.get("estimatedCostUsd", 0.0)),
        "returned_model_id": str(final_event.get("returnedModelId", "unknown")),
        "answer": answer,
        "infra_error": False,
    }


def aggregate_case_level(
    results: list[dict[str, Any]], n_trials: int
) -> dict[str, Any]:
    """Computes case-level pass (>=2 of 3 trials, or >=1 if n_trials==1), pass@k, and consistency."""
    by_case: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_case[str(r["case_id"])].append(r)

    n_cases = len(by_case)
    majority = 2 if n_trials >= 3 else 1
    case_pass = 0
    case_tool = 0
    case_claims = 0
    pass_at_k = 0
    consistent = 0

    for trials in by_case.values():
        p_cnt = sum(1 for t in trials if t.get("passed"))
        t_cnt = sum(1 for t in trials if t.get("tool_ok"))
        c_cnt = sum(1 for t in trials if t.get("claims_ok"))
        if p_cnt >= majority:
            case_pass += 1
        if t_cnt >= majority:
            case_tool += 1
        if c_cnt >= majority:
            case_claims += 1
        if p_cnt >= 1:
            pass_at_k += 1
        if p_cnt == 0 or p_cnt == len(trials):
            consistent += 1

    return {
        "n_cases": n_cases,
        "majority_rule": f">={majority}/{n_trials}",
        "case_overall_pass": {
            "count": case_pass,
            "total": n_cases,
            "wilson_95": wilson_ci(case_pass, n_cases),
        },
        "case_tool_ok": {
            "count": case_tool,
            "total": n_cases,
            "wilson_95": wilson_ci(case_tool, n_cases),
        },
        "case_claims_ok": {
            "count": case_claims,
            "total": n_cases,
            "wilson_95": wilson_ci(case_claims, n_cases),
        },
        "pass_at_k": {
            "count": pass_at_k,
            "total": n_cases,
            "wilson_95": wilson_ci(pass_at_k, n_cases),
        },
        "consistency_rate": round(consistent / n_cases, 4) if n_cases else 0.0,
    }


def write_blind_hand_label_files(
    results: list[dict[str, Any]], csv_path: Path, verifier_key_path: Path
) -> None:
    """Exports a BLIND hand-labelling CSV (no verified/unverifiedNumbers columns) and writes the
    verifier verdicts to a separate key file joined by (case_id, trial) after labelling.
    """
    import json

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "case_id",
        "trial",
        "category",
        "called_tools",
        "infra_error",
        "answer",
        "correct",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(
                {
                    "case_id": r["case_id"],
                    "trial": r.get("trial", 1),
                    "category": r["category"],
                    "called_tools": ",".join(r.get("called_tools", [])),
                    "infra_error": r.get("infra_error", False),
                    "answer": str(r.get("answer", "")).replace("\n", " "),
                    "correct": "",
                }
            )

    verifier_key = [
        {
            "case_id": str(r["case_id"]),
            "trial": int(r.get("trial", 1)),
            "verified": bool(r.get("verified", False)),
            "unverified_numbers": r.get("unverified_numbers", []),
            "unverified_family_ids": r.get("unverified_family_ids", []),
        }
        for r in results
    ]
    verifier_key_path.parent.mkdir(parents=True, exist_ok=True)
    verifier_key_path.write_text(
        json.dumps(verifier_key, indent=2) + "\n", encoding="utf-8"
    )


def compute_verifier_rates_from_csv(
    csv_path: Path, verifier_key_path: Path
) -> dict[str, Any]:
    """Joins the blind hand-labelled CSV with the separate verifier key by (case_id, trial)."""
    import json

    key_rows = json.loads(verifier_key_path.read_text(encoding="utf-8"))
    ver_by_key = {
        (str(k["case_id"]), int(k["trial"])): bool(k["verified"]) for k in key_rows
    }

    correct_total = 0
    verifier_fp = 0
    wrong_total = 0
    verifier_fn = 0
    with csv_path.open("r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            label = row.get("correct", "").strip().lower()
            if label not in ("true", "false", "1", "0", "yes", "no"):
                continue
            key = (str(row["case_id"]), int(row["trial"]))
            if key not in ver_by_key:
                continue
            is_correct = label in ("true", "1", "yes")
            is_verified = ver_by_key[key]
            if is_correct:
                correct_total += 1
                if not is_verified:
                    verifier_fp += 1
            else:
                wrong_total += 1
                if is_verified:
                    verifier_fn += 1
    return {
        "hand_labelled_correct": correct_total,
        "hand_labelled_wrong": wrong_total,
        "verifier_false_positives": verifier_fp,
        "verifier_false_positive_rate": (
            round(verifier_fp / correct_total, 4) if correct_total else 0.0
        ),
        "verifier_false_positive_wilson_95": wilson_ci(verifier_fp, correct_total),
        "verifier_false_negative_count": verifier_fn,
    }
