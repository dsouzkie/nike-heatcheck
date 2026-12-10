"""Real HTTP latency benchmark against a live uvicorn ml-service process."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import duckdb
import httpx
import numpy as np


def run_benchmark(
    model_dir: Path = Path("data/models/lgbm-oof-sigmoid-v2"),
    scores_dir: Path = Path("data/scores"),
    week: str = "2020-05-25",
    port: int = 18001,
    warmup: int = 20,
    n_requests: int = 200,
) -> dict[str, object]:
    snap_path = scores_dir / f"week={week}" / "feature_snapshot.parquet"
    meta = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
    feature_cols: list[str] = list(meta["feature_columns"])

    con = duckdb.connect()
    try:
        col_sql = ", ".join(f'"{c}"' for c in feature_cols)
        row = con.execute(
            f"SELECT family_id, {col_sql} FROM read_parquet('{snap_path.as_posix()}') LIMIT 1"
        ).fetchone()
    finally:
        con.close()
    assert row is not None
    family_id = str(row[0])
    features = {
        col: (None if val is None or (isinstance(val, float) and np.isnan(val)) else float(val))
        for col, val in zip(feature_cols, row[1:], strict=True)
    }
    payload = {"items": [{"family_id": family_id, "features": features}]}

    env = dict(os.environ)
    env["MODEL_DIR"] = str(model_dir.resolve())
    env["SCORES_DIR"] = str(scores_dir.resolve())

    t_spawn = time.perf_counter()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "heatcheck_ml_service.app:get_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    base_url = f"http://127.0.0.1:{port}"
    try:
        # Measure cold start: process spawn until first /health 200
        cold_start_ms: float | None = None
        deadline = time.perf_counter() + 30.0
        with httpx.Client(timeout=5.0) as client:
            while time.perf_counter() < deadline:
                try:
                    r = client.get(f"{base_url}/health")
                    if r.status_code == 200:
                        cold_start_ms = (time.perf_counter() - t_spawn) * 1000.0
                        break
                except httpx.HTTPError:
                    time.sleep(0.05)
            if cold_start_ms is None:
                raise RuntimeError("uvicorn ml-service failed to become healthy within 30s")

            # Warm-up (excluded from measured stats)
            for _ in range(warmup):
                wr = client.post(f"{base_url}/score", json=payload)
                assert wr.status_code == 200

            # Measured single-family HTTP POST /score requests
            latencies_ms: list[float] = []
            for _ in range(n_requests):
                t0 = time.perf_counter()
                resp = client.post(f"{base_url}/score", json=payload)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                assert resp.status_code == 200
                latencies_ms.append(elapsed_ms)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    arr = np.asarray(latencies_ms, dtype=float)
    return {
        "hardware": {
            "os": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
        },
        "model_version": meta["model_version"],
        "cold_start_ms": round(cold_start_ms, 1),
        "warmup_requests_excluded": warmup,
        "measured_requests": n_requests,
        "p50_ms": round(float(np.percentile(arr, 50)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
        "p99_ms": round(float(np.percentile(arr, 99)), 2),
        "mean_ms": round(float(np.mean(arr)), 2),
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
