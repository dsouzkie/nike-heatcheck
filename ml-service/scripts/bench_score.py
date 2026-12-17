"""Real HTTP latency benchmark over varying payloads for /score, /explain, and /whatif."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import duckdb
import httpx
import numpy as np


def _summarize(latencies_ms: list[float]) -> dict[str, float]:
    arr = np.asarray(latencies_ms, dtype=float)
    return {
        "p50_ms": round(float(np.percentile(arr, 50)), 2),
        "p95_ms": round(float(np.percentile(arr, 95)), 2),
        "p99_ms": round(float(np.percentile(arr, 99)), 2),
        "mean_ms": round(float(np.mean(arr)), 2),
    }


def run_benchmark(
    model_dir: Path = Path("data/models/lgbm-oof-sigmoid-v2"),
    scores_dir: Path = Path("data/scores"),
    week: str = "2020-05-25",
    port: int = 18001,
    base_url: str | None = None,
    warmup: int = 20,
    n_score_requests: int = 200,
    n_explain_requests: int = 50,
    n_whatif_requests: int = 50,
) -> dict[str, Any]:
    snap_path = scores_dir / f"week={week}" / "feature_snapshot.parquet"
    meta = json.loads((model_dir / "metadata.json").read_text(encoding="utf-8"))
    feature_cols: list[str] = list(meta["feature_columns"])
    bounds = meta["feature_bounds_p1_p99"]

    total_needed = warmup + n_score_requests
    con = duckdb.connect()
    try:
        col_sql = ", ".join(f'"{c}"' for c in feature_cols)
        rows = con.execute(
            f"SELECT family_id, {col_sql} FROM read_parquet('{snap_path.as_posix()}') "
            f"ORDER BY hash(family_id) LIMIT {total_needed}"
        ).fetchall()
    finally:
        con.close()

    assert len(rows) >= total_needed, f"Expected >= {total_needed} families in snapshot"

    score_payloads: list[dict[str, Any]] = []
    family_ids: list[str] = []
    for row in rows:
        fam_id = str(row[0])
        family_ids.append(fam_id)
        feats = {
            col: (None if val is None or (isinstance(val, float) and np.isnan(val)) else float(val))
            for col, val in zip(feature_cols, row[1:], strict=True)
        }
        score_payloads.append({"items": [{"family_id": fam_id, "features": feats}]})

    # Choose a valid midpoint value inside [p1, p99] for velocity_ratio what-if edits
    v_lo, v_hi = float(bounds["velocity_ratio"][0]), float(bounds["velocity_ratio"][1])
    whatif_target_val = round(0.5 * (v_lo + v_hi), 4)

    proc: subprocess.Popen[bytes] | None = None
    cold_start_ms: float | None = None
    target_url = base_url

    if target_url is None:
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
        target_url = f"http://127.0.0.1:{port}"
    else:
        t_spawn = time.perf_counter()

    try:
        deadline = time.perf_counter() + 30.0
        with httpx.Client(timeout=10.0) as client:
            while time.perf_counter() < deadline:
                try:
                    r = client.get(f"{target_url}/health")
                    if r.status_code == 200:
                        cold_start_ms = (time.perf_counter() - t_spawn) * 1000.0
                        break
                except httpx.HTTPError:
                    time.sleep(0.05)
            if cold_start_ms is None:
                raise RuntimeError(f"ml-service at {target_url} failed health check within 30s")

            # Warm-up (excluded from measured stats)
            for i in range(warmup):
                assert client.post(f"{target_url}/score", json=score_payloads[i]).status_code == 200
            for i in range(min(5, warmup)):
                assert (
                    client.post(
                        f"{target_url}/explain",
                        json={"family_id": family_ids[i], "week": week, "top_k": 5},
                    ).status_code
                    == 200
                )

            # Measured /score over distinct varying families
            score_lats: list[float] = []
            measured_fams = family_ids[warmup : warmup + n_score_requests]
            for payload in score_payloads[warmup : warmup + n_score_requests]:
                t0 = time.perf_counter()
                resp = client.post(f"{target_url}/score", json=payload)
                score_lats.append((time.perf_counter() - t0) * 1000.0)
                assert resp.status_code == 200

            # Measured /explain over distinct families reading feature_snapshot.parquet
            explain_lats: list[float] = []
            for fam_id in measured_fams[:n_explain_requests]:
                t0 = time.perf_counter()
                resp = client.post(
                    f"{target_url}/explain",
                    json={"family_id": fam_id, "week": week, "top_k": 5},
                )
                explain_lats.append((time.perf_counter() - t0) * 1000.0)
                assert resp.status_code == 200

            # Measured /whatif over distinct families reading feature_snapshot.parquet
            whatif_lats: list[float] = []
            for fam_id in measured_fams[:n_whatif_requests]:
                t0 = time.perf_counter()
                resp = client.post(
                    f"{target_url}/whatif",
                    json={
                        "family_id": fam_id,
                        "week": week,
                        "edits": [
                            {"feature": "velocity_ratio", "mode": "set", "value": whatif_target_val}
                        ],
                    },
                )
                whatif_lats.append((time.perf_counter() - t0) * 1000.0)
                assert resp.status_code == 200
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    return {
        "mode": "external_container_or_url" if base_url else "local_uvicorn_process",
        "hardware": {
            "os": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
        },
        "model_version": meta["model_version"],
        "cold_start_ms": round(cold_start_ms, 1) if base_url is None else None,
        "warmup_requests_excluded": warmup,
        "distinct_score_families": len(set(measured_fams)),
        "score": {"n_requests": n_score_requests, **_summarize(score_lats)},
        "explain": {"n_requests": n_explain_requests, **_summarize(explain_lats)},
        "whatif": {"n_requests": n_whatif_requests, **_summarize(whatif_lats)},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark ml-service /score, /explain, /whatif.")
    parser.add_argument("--base-url", type=str, default=None)
    parser.add_argument("--port", type=int, default=18001)
    parser.add_argument("--n-score", type=int, default=200)
    parser.add_argument("--n-explain", type=int, default=50)
    parser.add_argument("--n-whatif", type=int, default=50)
    args = parser.parse_args()
    print(
        json.dumps(
            run_benchmark(
                base_url=args.base_url,
                port=args.port,
                n_score_requests=args.n_score,
                n_explain_requests=args.n_explain,
                n_whatif_requests=args.n_whatif,
            ),
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
