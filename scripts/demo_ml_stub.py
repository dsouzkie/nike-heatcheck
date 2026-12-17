"""Lightweight fixture-backed ML stub for docker-compose --profile demo and CI Playwright E2E.

Enforces the real committed [p1, p99] bounds from metrics/whatif_bounds.json so out-of-bounds
What-If edits return genuine HTTP 422 responses through core-api to the React UI.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="HeatCheck Demo ML Stub")

BOUNDS_PATH = Path("/app/metrics/whatif_bounds.json")
SEED_PATH = Path("/app/fixtures/week_2020_05_25_seed.json")


def _load_bounds() -> dict[str, list[float]]:
    data = json.loads(BOUNDS_PATH.read_text(encoding="utf-8"))
    return data["bounds_p1_p99"]


def _load_seed() -> dict[str, Any]:
    return json.loads(SEED_PATH.read_text(encoding="utf-8"))


class ExplainRequest(BaseModel):
    family_id: str
    week: str


class FeatureEdit(BaseModel):
    feature: str
    mode: str
    value: float


class WhatIfRequest(BaseModel):
    family_id: str
    week: str
    edits: list[FeatureEdit]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "demo-fixture"}


def _lookup_score(seed: dict[str, Any], family_id: str) -> tuple[float, float]:
    score = next(
        (s for s in seed.get("weekly_scores", []) if s["family_id"] == family_id),
        None,
    )
    if score:
        return float(score["raw_score"]), float(score["calibrated_prob"])
    return 0.42, 0.31


@app.post("/explain")
def explain(req: ExplainRequest) -> dict[str, Any]:
    seed = _load_seed()
    raw, prob = _lookup_score(seed, req.family_id)
    reasons_map = seed.get("reasons", {})
    reasons = reasons_map.get(req.family_id) or [
        {
            "feature": "active_variants",
            "value": 8.0,
            "contribution": 0.48,
            "unit": "log-odds",
            "direction": "increases_risk",
            "text": "Active variants (4w): 8 (+0.48 log-odds)",
        },
        {
            "feature": "velocity_ratio",
            "value": 0.72,
            "contribution": 0.24,
            "unit": "log-odds",
            "direction": "increases_risk",
            "text": "Velocity ratio (4w/prev 4w): 0.72 (+0.24 log-odds)",
        },
    ]
    return {
        "family_id": req.family_id,
        "week": req.week,
        "raw_score": raw,
        "calibrated_prob": prob,
        "model_version": "lgbm-oof-sigmoid-v2",
        "reasons": reasons,
    }


@app.post("/whatif")
def whatif(req: WhatIfRequest) -> dict[str, Any]:
    bounds = _load_bounds()
    seed = _load_seed()
    base_raw, base_prob = _lookup_score(seed, req.family_id)

    delta_raw = 0.0
    for edit in req.edits:
        if edit.feature not in bounds:
            raise HTTPException(status_code=422, detail=f"Unknown feature: {edit.feature}")
        lo, hi = bounds[edit.feature]
        if edit.mode == "set":
            candidate = edit.value
        elif edit.mode == "multiply":
            mid = (lo + hi) / 2.0
            candidate = mid * edit.value
        elif edit.mode == "add":
            mid = (lo + hi) / 2.0
            candidate = mid + edit.value
        else:
            raise HTTPException(status_code=422, detail=f"Unsupported edit mode: {edit.mode}")

        if candidate < lo or candidate > hi:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Edited value {candidate:.2f} for '{edit.feature}' is outside "
                    f"model training range [p1={lo:.2f}, p99={hi:.2f}]"
                ),
            )
        span = max(1e-6, hi - lo)
        delta_raw += ((candidate - (lo + hi) / 2.0) / span) * 0.35

    stub_entry = seed.get("whatif_stubs", {}).get(req.family_id)
    if (
        stub_entry
        and len(req.edits) == 1
        and req.edits[0].feature == "velocity_ratio"
        and abs(req.edits[0].value - float(stub_entry["edit_val"])) < 0.01
    ):
        return stub_entry["response"]

    cf_raw = base_raw + delta_raw
    cf_prob = 1.0 / (1.0 + math.exp(-cf_raw))
    return {
        "family_id": req.family_id,
        "week": req.week,
        "baseline_raw_score": round(base_raw, 4),
        "baseline_calibrated_prob": round(base_prob, 4),
        "counterfactual_raw_score": round(cf_raw, 4),
        "counterfactual_calibrated_prob": round(cf_prob, 4),
        "delta_calibrated_prob": round(cf_prob - base_prob, 4),
        "model_version": "lgbm-oof-sigmoid-v2",
        "disclaimer": "Model sensitivity analysis, not causal effect.",
    }
