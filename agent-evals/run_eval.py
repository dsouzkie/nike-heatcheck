"""HTTP evaluation harness driving core-api POST /v1/agent/chat over SSE (ADR-0021, ADR-0024).

Features:
- Configurable RPM throttling (--rpm) for free-tier providers (Gemini free tier / Groq).
- Exponential backoff retry on HTTP 429 / 5xx (honoring Retry-After when present).
- Resume mode (--resume) skipping already-completed (case_id, trial) pairs via JSONL checkpoint.
- Logs returned_model_id per call and FAILS immediately if returned_model_id changes mid-run.
- Enforces --confirm-final for --split test and logs test executions to agent-evals/eval_audit.log.
- Labels replay runs 'replay_regression_check' and costs 'estimated / free tier'.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from eval_metrics import (
    aggregate_case_level,
    evaluate_case_result,
    wilson_ci,
    write_blind_hand_label_files,
)

SMOKE_DEV_CASE_IDS = ("exp_dev_01", "wif_dev_01", "oos_dev_01")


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
    client: httpx.Client,
    base_url: str,
    token: str,
    question: str,
    max_retries: int = 5,
    initial_backoff_s: float = 1.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[list[str], dict[str, Any], float]:
    """Calls POST /v1/agent/chat over SSE with exponential backoff on HTTP 429 / 5xx."""
    attempt = 0
    while True:
        attempt += 1
        called_tools: list[str] = []
        final_event: dict[str, Any] = {}
        t0 = time.perf_counter()
        try:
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
                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt > max_retries:
                        resp.raise_for_status()
                    retry_after = resp.headers.get("Retry-After")
                    wait_s = (
                        float(retry_after)
                        if retry_after and retry_after.replace(".", "", 1).isdigit()
                        else initial_backoff_s * (2.0 ** (attempt - 1))
                    )
                    sleep_fn(wait_s)
                    continue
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
        except httpx.TransportError:
            if attempt > max_retries:
                raise
            sleep_fn(initial_backoff_s * (2.0 ** (attempt - 1)))


_JAVA_LINE_COMMENT = re.compile(r"//[^\n]*")
_JAVA_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_SYSTEM_PROMPT_RE = re.compile(r'SYSTEM_PROMPT\s*=\s*"""(.*?)""";', re.DOTALL)
_TOOL_DEFS_RE = re.compile(
    r"public\s+List<LlmClient\.ToolDefinition>\s+toolDefinitions\(\)\s*\{(.*?)\n  \}",
    re.DOTALL,
)


def compute_prompt_config_hash(
    model: str,
    temperature: float = 0.0,
    orchestrator_path: Path = Path(
        "core-api/application/src/main/java/com/heatcheck/application/agent/AgentOrchestrator.java"
    ),
    tool_executor_path: Path = Path(
        "core-api/application/src/main/java/com/heatcheck/application/agent/AgentToolExecutor.java"
    ),
) -> str:
    """Canonical SHA-256 hash of system prompt + tool schemas/descriptions + model + temperature.

    Matches RecordReplayLlmClient's canonical JSON hashing scheme and ignores unrelated Java
    comments or code outside SYSTEM_PROMPT and toolDefinitions().
    """
    sys_prompt = ""
    if orchestrator_path.is_file():
        src = orchestrator_path.read_text(encoding="utf-8")
        m = _SYSTEM_PROMPT_RE.search(src)
        sys_prompt = m.group(1).strip() if m else ""

    tools_block = ""
    if tool_executor_path.is_file():
        tsrc = tool_executor_path.read_text(encoding="utf-8")
        tm = _TOOL_DEFS_RE.search(tsrc)
        raw_tools = tm.group(1) if tm else ""
        no_comments = _JAVA_LINE_COMMENT.sub("", _JAVA_BLOCK_COMMENT.sub("", raw_tools))
        tools_block = " ".join(no_comments.split())

    canonical = json.dumps(
        {
            "model": model,
            "temperature": float(temperature),
            "systemPrompt": sys_prompt,
            "tools": tools_block,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_file_hash(path: Path) -> str:
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return "missing"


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
    provider: str = "gemini-free-tier",
    configured_model: str = "gemini-2.5-flash",
    rpm: float = 10.0,
    resume: bool = False,
    checkpoint_path: Path | None = None,
    prompt_version_hash: str | None = None,
    audit_log_path: Path = Path("agent-evals/eval_audit.log"),
    call_fn: Callable[
        [httpx.Client, str, str, str], tuple[list[str], dict[str, Any], float]
    ]
    | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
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
            "provider": provider,
            "configured_model": configured_model,
            "n_trials": n_trials,
        }
        with audit_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    cases = [c for c in golden["cases"] if c["split"] == split]
    token = mint_dev_jwt(jwt_secret)

    # Load prior checkpoint rows when --resume is enabled (keyed by prompt_version_hash)
    resolved_prompt_hash = prompt_version_hash or compute_prompt_config_hash(
        model=configured_model, temperature=0.0
    )
    criteria_hash = compute_file_hash(Path("docs/agent-eval-criteria.md"))
    results: list[dict[str, Any]] = []
    completed_keys: set[tuple[str, int]] = set()
    pinned_returned_model: str | None = None
    total_estimated_cost = 0.0

    if resume and checkpoint_path is not None and checkpoint_path.is_file():
        for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            ckpt_hash = row.get("prompt_version_hash")
            if ckpt_hash != resolved_prompt_hash:
                raise RuntimeError(
                    f"Refusing to resume: checkpoint prompt_version_hash '{ckpt_hash}' "
                    f"differs from current '{resolved_prompt_hash}'."
                )
            results.append(row)
            completed_keys.add((str(row["case_id"]), int(row["trial"])))
            total_estimated_cost += float(row.get("estimated_cost_usd", 0.0))
            rm = str(row.get("returned_model_id", ""))
            if rm:
                if pinned_returned_model is None:
                    pinned_returned_model = rm
                elif pinned_returned_model != rm:
                    raise RuntimeError(
                        f"Returned model id drifted in checkpoint: "
                        f"'{pinned_returned_model}' vs '{rm}'"
                    )

    min_interval_s = (60.0 / rpm) if rpm > 0 else 0.0
    last_call_ts = 0.0
    invoke = call_fn or (
        lambda c, u, t, q: call_agent_sse(c, u, t, q, sleep_fn=sleep_fn)
    )

    with httpx.Client() as client:
        for case in cases:
            for trial in range(1, n_trials + 1):
                key = (str(case["id"]), trial)
                if key in completed_keys:
                    continue
                if max_spend_usd > 0 and total_estimated_cost >= max_spend_usd:
                    raise RuntimeError(
                        f"Estimated spend ${total_estimated_cost:.4f} reached cap ${max_spend_usd:.2f}"
                    )

                if min_interval_s > 0 and last_call_ts > 0:
                    elapsed = time.monotonic() - last_call_ts
                    if elapsed < min_interval_s:
                        sleep_fn(min_interval_s - elapsed)
                last_call_ts = time.monotonic()

                tools, final_ev, lat_ms = invoke(
                    client, base_url, token, case["question"]
                )
                res = evaluate_case_result(case, tools, final_ev)
                res["trial"] = trial
                res["latency_ms"] = round(lat_ms, 2)
                res["prompt_version_hash"] = resolved_prompt_hash

                # Enforce single consistent returned_model_id across the entire run
                rm = res["returned_model_id"]
                if pinned_returned_model is None:
                    pinned_returned_model = rm
                elif rm != pinned_returned_model:
                    raise RuntimeError(
                        f"Returned model id changed mid-run on {case['id']} trial {trial}: "
                        f"expected '{pinned_returned_model}', got '{rm}'"
                    )

                total_estimated_cost += res["estimated_cost_usd"]
                results.append(res)
                completed_keys.add(key)

                if checkpoint_path is not None:
                    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                    with checkpoint_path.open("a", encoding="utf-8") as cf:
                        cf.write(json.dumps(res) + "\n")

    n_total = len(results)
    n_pass = sum(1 for r in results if r["passed"])
    n_tool = sum(1 for r in results if r["tool_ok"])
    n_ver = sum(1 for r in results if r["verified"])
    n_claims = sum(1 for r in results if r["claims_ok"])
    n_regen = sum(1 for r in results if r["regenerated"])
    n_infra = sum(1 for r in results if r.get("infra_error", False))
    infra_rate = (n_infra / n_total) if n_total else 0.0
    latencies_ms = [float(r["latency_ms"]) for r in results]
    lat_arr = (
        np.asarray(latencies_ms, dtype=float) if latencies_ms else np.asarray([0.0])
    )

    return {
        "provider": provider,
        "configured_model": configured_model,
        "returned_model_id": pinned_returned_model or "unknown",
        "prompt_version_hash": resolved_prompt_hash,
        "criteria_file_hash": criteria_hash,
        "cost_label": "estimated / free tier",
        "free_tier_caveat": (
            f"Results are for free-tier model {provider}/{pinned_returned_model or configured_model}, "
            "not a production model."
        ),
        "run_type": "replay_regression_check"
        if mode == "replay"
        else "live_quality_eval",
        "run_valid": infra_rate <= 0.10,
        "infra_error_rate": round(infra_rate, 4),
        "split": split,
        "mode": mode,
        "n_trials_per_case": n_trials,
        "n_evaluations": n_total,
        "case_level": aggregate_case_level(results, n_trials),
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
        "results": results,
    }


def run_smoke(
    golden_path: Path,
    base_url: str,
    jwt_secret: str,
    call_fn: Callable[
        [httpx.Client, str, str, str], tuple[list[str], dict[str, Any], float]
    ]
    | None = None,
) -> list[dict[str, Any]]:
    """Runs 3 chosen dev cases, prints raw SSE summary + latency, writes nothing to test split."""
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    selected = [
        c
        for c in golden["cases"]
        if c["split"] == "dev" and c["id"] in SMOKE_DEV_CASE_IDS
    ]
    token = mint_dev_jwt(jwt_secret)
    invoke = call_fn or (lambda c, u, t, q: call_agent_sse(c, u, t, q))
    out: list[dict[str, Any]] = []
    with httpx.Client() as client:
        for case in selected:
            tools, final_ev, lat_ms = invoke(client, base_url, token, case["question"])
            row = {
                "case_id": case["id"],
                "category": case["category"],
                "called_tools": tools,
                "latency_ms": round(lat_ms, 2),
                "final_event": final_ev,
            }
            out.append(row)
            print(json.dumps(row, indent=2))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="HeatCheck Agent HTTP Evaluation Harness"
    )
    parser.add_argument(
        "--golden", type=Path, default=Path("agent-evals/golden_set.json")
    )
    parser.add_argument("--base-url", type=str, default="http://127.0.0.1:8080")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--mode", choices=["replay", "live"], default="live")
    parser.add_argument(
        "--smoke", action="store_true", help="Run 3 dev cases only, no test writes"
    )
    parser.add_argument("--provider", type=str, default="gemini-free-tier")
    parser.add_argument("--model", type=str, default="gemini-2.5-flash")
    parser.add_argument("--rpm", type=float, default=10.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--checkpoint", type=Path, default=None)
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

    if args.smoke:
        run_smoke(
            golden_path=args.golden, base_url=args.base_url, jwt_secret=args.jwt_secret
        )
        return 0

    ckpt = args.checkpoint
    if ckpt is None and args.out_json is not None:
        ckpt = args.out_json.with_suffix(".checkpoint.jsonl")

    # Prefer authoritative live promptConfigHash from core-api GET /v1/agent/config-hash
    live_hash: str | None = None
    try:
        tok = mint_dev_jwt(args.jwt_secret)
        r = httpx.get(
            f"{args.base_url.rstrip('/')}/v1/agent/config-hash",
            headers={"Authorization": f"Bearer {tok}"},
            timeout=5.0,
        )
        if r.status_code == 200:
            live_hash = str(r.json().get("promptConfigHash", "")) or None
    except Exception:
        live_hash = None

    summary = run_eval(
        golden_path=args.golden,
        base_url=args.base_url,
        split=args.split,
        mode=args.mode,
        confirm_final=args.confirm_final,
        n_trials=args.n_trials,
        max_spend_usd=args.max_spend_usd,
        jwt_secret=args.jwt_secret,
        provider=args.provider,
        configured_model=args.model,
        rpm=args.rpm,
        resume=args.resume,
        checkpoint_path=ckpt,
        prompt_version_hash=live_hash,
    )
    rendered = json.dumps(summary, indent=2)
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(rendered + "\n", encoding="utf-8")
        write_blind_hand_label_files(
            summary["results"],
            args.out_json.with_suffix(".hand_label.csv"),
            args.out_json.with_suffix(".verifier_key.json"),
        )
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
