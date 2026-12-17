"""Pydantic v2 request and response schemas for HeatCheck ml-service (ADR-0011, ADR-0014)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class HealthResponse(BaseModel):
    status: Literal["ok"]
    model_version: str
    artifact_format: str


class ScoreItemRequest(BaseModel):
    family_id: str = Field(..., min_length=1)
    features: dict[str, float | None]


class ScoreRequest(BaseModel):
    items: list[ScoreItemRequest] = Field(..., min_length=1)


class ScoreItemResponse(BaseModel):
    family_id: str
    raw_score: float
    calibrated_prob: float
    rank_in_request: int = Field(..., ge=1)


class ScoreResponse(BaseModel):
    model_version: str
    results: list[ScoreItemResponse]


class ExplainRequest(BaseModel):
    family_id: str = Field(..., min_length=1)
    week: str | None = Field(default=None, description="ISO week start YYYY-MM-DD")
    features: dict[str, float | None] | None = None
    top_k: int = Field(default=5, ge=1, le=20)

    @model_validator(mode="after")
    def require_week_or_features(self) -> ExplainRequest:
        if self.week is None and self.features is None:
            raise ValueError("Provide either 'week' (to read feature_snapshot) or 'features'.")
        return self


class ReasonResponse(BaseModel):
    feature: str
    value: float | None
    contribution: float
    unit: Literal["log-odds"] = "log-odds"
    direction: Literal["increases_risk", "decreases_risk"]
    text: str


class ExplainResponse(BaseModel):
    family_id: str
    week: str | None
    model_version: str
    raw_score: float
    calibrated_prob: float
    reasons: list[ReasonResponse]


class FeatureEdit(BaseModel):
    feature: str = Field(..., min_length=1)
    mode: Literal["multiply", "set"]
    value: float


class WhatIfRequest(BaseModel):
    family_id: str = Field(..., min_length=1)
    week: str | None = Field(default=None, description="ISO week start YYYY-MM-DD")
    features: dict[str, float | None] | None = None
    edits: list[FeatureEdit] = Field(..., min_length=1)

    @model_validator(mode="after")
    def require_week_or_features(self) -> WhatIfRequest:
        if self.week is None and self.features is None:
            raise ValueError("Provide either 'week' (to read feature_snapshot) or 'features'.")
        return self


class AppliedEditResponse(BaseModel):
    feature: str
    original_value: float | None
    new_value: float
    bounds_p1_p99: tuple[float, float]


class WhatIfResponse(BaseModel):
    family_id: str
    week: str | None
    model_version: str
    baseline_raw_score: float
    baseline_calibrated_prob: float
    counterfactual_raw_score: float
    counterfactual_calibrated_prob: float
    delta_raw_score: float
    delta_calibrated_prob: float
    applied_edits: list[AppliedEditResponse]
    disclaimer: Literal["Model sensitivity analysis, not causal effect."] = (
        "Model sensitivity analysis, not causal effect."
    )
