"""Observability tests for ml-service: W3C traceparent logs & low-cardinality /metrics."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi.testclient import TestClient

from heatcheck_ml_service.app import create_app


def _client() -> TestClient:
    root = Path(__file__).resolve().parents[2]
    model_dir = root / "data" / "models" / "lgbm-oof-sigmoid-v2"
    scores_dir = root / "data" / "scores"
    if not model_dir.exists():
        # Fall back to fixture test app if full model is absent in CI
        import pytest

        pytest.skip("Local serving model directory not present")
    return TestClient(create_app(model_dir=model_dir, scores_dir=scores_dir))


def test_traceparent_propagates_to_json_log_and_metrics_have_no_family_id_label(caplog) -> None:
    client = _client()
    trace_id = "0123456789abcdef0123456789abcdef"
    traceparent = f"00-{trace_id}-1111222233334444-01"

    with caplog.at_level(logging.INFO, logger="heatcheck.ml_service"):
        resp = client.get("/health", headers={"traceparent": traceparent})

    assert resp.status_code == 200
    assert resp.headers.get("X-Trace-Id") == trace_id
    parsed_logs = [
        json.loads(rec.message) for rec in caplog.records if rec.name == "heatcheck.ml_service"
    ]
    assert any(
        entry["trace_id"] == trace_id and entry["route"] == "/health" for entry in parsed_logs
    )

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.text
    assert 'ml_service_http_requests_total{method="GET",route="/health",status="200"}' in body
    assert "family_id" not in body
