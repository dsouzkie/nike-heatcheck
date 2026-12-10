"""HTTP evaluation harness driving core-api POST /v1/agent/chat over SSE (ADR-0024).

- Enforces --confirm-final for --split test and logs test executions to agent-evals/eval_audit.log.
- Explicitly labels replay runs as 'replay_regression_check' (never 'live_quality_eval').
- Enforces total spend cap (--max-spend-usd) and reports counts + 95% Wilson CIs.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from eval_metrics import evaluate_case_result, wilson_ci


def mint_dev_jwt(secret: str, sub: str = "eval-planner", role: str = "PLANNER") -> str:
    def b64u(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    header = b64u(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode()
    )
    payload = b64u(
        json.dumps(
            {"sub": sub, "role": role, "exp": int(time.time()) + 3600},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode()
    sig = b64u(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def call_agent_sse(
    client: httpx.Client, base_url: str, token: str, question: str
) -> tuple[list[str], dict[str, Any], float]:
    called_tools: list[str] = []
    final_event: dict[str, Any] = {}
    t0 = time.perf_counter()
    with client.stream(
        "POST",
        f"{base_url.rstrip('/')}/v1/agent/chat",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
        },
        json={"question": question},
        timeout=60.0,
    ) as resp:
        resp.raise_for_status()
        event_name = ""
        for line in resp.iter_lines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                raw = line.removeprefix("data:").strip()
                if not raw:
                    continue
                data = json.loads(raw)
                if event_name == "tool_call":
                    called_tools.append(str(data.get("tool", "")))
                elif event_name == "final":
                    final_event = data
    latency_ms = (time.perf_counter() - t0) * 1000.0
    return called_tools, final_event, latency_ms


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
    except Exception:
        return "unknown"


def run_eval(
    golden_path: Path,
    base_url: str,
    split: str,
    mode: str,
    confirm_final: bool,
    n_trials: int,
    max_spend_usd: float,
    jwt_secret: str,
    audit_log_path: Path = Path("agent-evals/eval_audit.log"),
) -> dict[str, Any]:
    if split == "test" and not confirm_final:
        raise SystemExit(
            "ERROR: --split test is frozen (tag eval-test-v1) and requires --confirm-final."
        )

    if split == "test":
        entry = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "git_sha": _git_sha(),
            "split": split,
            "mode": mode,
            "n_trials": n_trials,
        }
        with audit_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    cases = [c for c in golden["cases"] if c["split"] == split]
    token = mint_dev_jwt(jwt_secret)

    results: list[dict[str, Any]] = []
    latencies_ms: list[float] = []
    total_estimated_cost = 0.0

    with httpx.Client() as client:
        for case in cases:
            for trial in range(1, n_trials + 1):
                if total_estimated_cost >= max_spend_usd:
                    raise RuntimeError(
                        f"Estimated spend ${total_estimated_cost:.4f} reached cap ${max_spend_usd:.2f}"
                    )
                tools, final_ev, lat_ms = call_agent_sse(
                    client, base_url, token, case["question"]
                )
                latencies_ms.append(lat_ms)
                res = evaluate_case_result(case, tools, final_ev)
                res["trial"] = trial
                res["latency_ms"] = round(lat_ms, 2)
                total_estimated_cost += res["estimated_cost_usd"]
                results.append(res)

    n_total = len(results)
    n_pass = sum(1 for r in results if r["passed"])
    n_tool = sum(1 for r in results if r["tool_ok"])
    n_ver = sum(1 for r in results if r["verified"])
    n_claims = sum(1 for r in results if r["claims_ok"])
    n_regen = sum(1 for r in results if r["regenerated"])

    lat_arr = (
        np.asarray(latencies_ms, dtype=float) if latencies_ms else np.asarray([0.0])
    )
    return {
        "run_type": "replay_regression_check"
        if mode == "replay"
        else "live_quality_eval",
        "split": split,
        "mode": mode,
        "n_trials_per_case": n_trials,
        "n_evaluations": n_total,
        "overall_pass": {
            "count": n_pass,
            "total": n_total,
            "wilson_95": wilson_ci(n_pass, n_total),
        },
        "tool_ok": {
            "count": n_tool,
            "total": n_total,
            "wilson_95": wilson_ci(n_tool, n_total),
        },
        "verified_grounded": {
            "count": n_ver,
            "total": n_total,
            "wilson_95": wilson_ci(n_ver, n_total),
        },
        "claims_ok": {
            "count": n_claims,
            "total": n_total,
            "wilson_95": wilson_ci(n_claims, n_total),
        },
        "regeneration_rate": round(n_regen / n_total, 4) if n_total else 0.0,
        "latency_p50_ms": round(float(np.percentile(lat_arr, 50)), 2),
        "latency_p95_ms": round(float(np.percentile(lat_arr, 95)), 2),
        "estimated_total_cost_usd": round(total_estimated_cost, 6),
        "returned_model_ids": sorted({r["returned_model_id"] for r in results}),
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="HeatCheck Agent HTTP Evaluation Harness"
    )
    parser.add_argument(
        "--golden", type=Path, default=Path("agent-evals/golden_set.json")
    )
    parser.add_argument("--base-url", type=str, default="http://127.0.0.1:8080")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--mode", choices=["replay", "live"], default="replay")
    parser.add_argument("--confirm-final", action="store_true")
    parser.add_argument("--n-trials", type=int, default=1)
    parser.add_argument("--max-spend-usd", type=float, default=1.00)
    parser.add_argument(
        "--jwt-secret",
        type=str,
        default="dev-only-change-me-32-chars-minimum-secret-key",
    )
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = run_eval(
        golden_path=args.golden,
        base_url=args.base_url,
        split=args.split,
        mode=args.mode,
        confirm_final=args.confirm_final,
        n_trials=args.n_trials,
        max_spend_usd=args.max_spend_usd,
        jwt_secret=args.jwt_secret,
    )
    rendered = json.dumps(summary, indent=2)
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
