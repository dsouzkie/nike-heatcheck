"""FastAPI application for HeatCheck ml-service (/health, /score, /explain, /whatif)."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException

from heatcheck_ml_service.model_store import FeatureSnapshotStore, ServingModel
from heatcheck_ml_service.schemas import (
    AppliedEditResponse,
    ExplainRequest,
    ExplainResponse,
    HealthResponse,
    ReasonResponse,
    ScoreItemResponse,
    ScoreRequest,
    ScoreResponse,
    WhatIfRequest,
    WhatIfResponse,
)


def create_app(
    model_dir: Path | None = None,
    scores_dir: Path | None = None,
) -> FastAPI:
    resolved_model_dir = model_dir or Path(
        os.environ.get("MODEL_DIR", "data/models/lgbm-oof-sigmoid-v2")
    )
    resolved_scores_dir = scores_dir or Path(os.environ.get("SCORES_DIR", "data/scores"))

    model = ServingModel.load(resolved_model_dir)
    snapshots = FeatureSnapshotStore(resolved_scores_dir, model.feature_columns)

    app = FastAPI(
        title="HeatCheck ML Service",
        version="0.1.0",
        description=(
            "Stateless inference service for weekly markdown-onset risk scoring, "
            "SHAP log-odds explanations, and p1/p99-bounded counterfactual sensitivity."
        ),
    )

    def _resolve_features(
        family_id: str, week: str | None, direct: dict[str, float | None] | None
    ) -> dict[str, float | None]:
        if direct is not None:
            return direct
        assert week is not None
        loaded = snapshots.get_features(family_id, week, model.feature_columns)
        if loaded is None:
            raise HTTPException(
                status_code=404,
                detail=f"No feature snapshot found for family_id='{family_id}', week='{week}'.",
            )
        return loaded

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            model_version=model.model_version,
            artifact_format=model.artifact_format,
        )

    @app.post("/score", response_model=ScoreResponse)
    def score(req: ScoreRequest) -> ScoreResponse:
        matrix = np.vstack([model.dict_to_vector(item.features) for item in req.items])
        raw_scores, cal_probs = model.score_matrix(matrix)

        # Deterministic rank_in_request: raw_score descending, tie-break by family_id ascending
        keys = [(-float(raw_scores[i]), req.items[i].family_id, i) for i in range(len(req.items))]
        keys.sort()
        ranks = [0] * len(req.items)
        for rank_pos, (_, _, orig_idx) in enumerate(keys, start=1):
            ranks[orig_idx] = rank_pos

        results = [
            ScoreItemResponse(
                family_id=req.items[i].family_id,
                raw_score=float(raw_scores[i]),
                calibrated_prob=float(cal_probs[i]),
                rank_in_request=ranks[i],
            )
            for i in range(len(req.items))
        ]
        return ScoreResponse(model_version=model.model_version, results=results)

    @app.post("/explain", response_model=ExplainResponse)
    def explain(req: ExplainRequest) -> ExplainResponse:
        feats = _resolve_features(req.family_id, req.week, req.features)
        vec = model.dict_to_vector(feats)
        raw_arr, cal_arr = model.score_matrix(vec)
        reasons = [ReasonResponse(**r) for r in model.explain_vector(vec, top_k=req.top_k)]
        return ExplainResponse(
            family_id=req.family_id,
            week=req.week,
            model_version=model.model_version,
            raw_score=float(raw_arr[0]),
            calibrated_prob=float(cal_arr[0]),
            reasons=reasons,
        )

    @app.post("/whatif", response_model=WhatIfResponse)
    def whatif(req: WhatIfRequest) -> WhatIfResponse:
        base_feats = _resolve_features(req.family_id, req.week, req.features)
        edited_feats = dict(base_feats)
        bounds = model.bounds_p1_p99
        valid_cols = set(model.feature_columns)
        applied: list[AppliedEditResponse] = []

        for edit in req.edits:
            if edit.feature not in valid_cols:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unknown feature '{edit.feature}'.",
                )
            orig = edited_feats.get(edit.feature)
            if edit.mode == "multiply":
                if orig is None:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Cannot multiply missing feature '{edit.feature}'.",
                    )
                new_val = float(orig) * float(edit.value)
            else:
                new_val = float(edit.value)

            lo, hi = bounds[edit.feature]
            if new_val < lo or new_val > hi:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Edited value {new_val:.4f} for '{edit.feature}' falls outside "
                        f"training [p1, p99] bounds [{lo:.4f}, {hi:.4f}]."
                    ),
                )
            edited_feats[edit.feature] = new_val
            applied.append(
                AppliedEditResponse(
                    feature=edit.feature,
                    original_value=orig,
                    new_value=new_val,
                    bounds_p1_p99=(lo, hi),
                )
            )

            # Recompute dependent feature variant_growth_4w when active_variants is scaled
            if (
                edit.feature == "active_variants"
                and orig is not None
                and orig > 0
                and edited_feats.get("variant_growth_4w") is not None
            ):
                prev_growth = float(edited_feats["variant_growth_4w"])  # type: ignore[arg-type]
                # orig / lag_4 = 1 + prev_growth  =>  new_val / lag_4 - 1 = (new_val/orig)*(1+g) - 1
                recomputed = (new_val / float(orig)) * (1.0 + prev_growth) - 1.0
                g_lo, g_hi = bounds["variant_growth_4w"]
                edited_feats["variant_growth_4w"] = float(np.clip(recomputed, g_lo, g_hi))

        base_vec = model.dict_to_vector(base_feats)
        cf_vec = model.dict_to_vector(edited_feats)
        base_raw, base_cal = model.score_matrix(base_vec)
        cf_raw, cf_cal = model.score_matrix(cf_vec)

        return WhatIfResponse(
            family_id=req.family_id,
            week=req.week,
            model_version=model.model_version,
            baseline_raw_score=float(base_raw[0]),
            baseline_calibrated_prob=float(base_cal[0]),
            counterfactual_raw_score=float(cf_raw[0]),
            counterfactual_calibrated_prob=float(cf_cal[0]),
            delta_raw_score=float(cf_raw[0] - base_raw[0]),
            delta_calibrated_prob=float(cf_cal[0] - base_cal[0]),
            applied_edits=applied,
        )

    return app


def get_app() -> FastAPI:
    return create_app()
