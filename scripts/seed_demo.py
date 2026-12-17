"""Seed the running HeatCheck demo stack (core-api-demo) with real week_2020_05_25_seed.json
scores via POST /v1/admin/scoring-runs/import (excludes synthetic injection family 0999999)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = os.environ.get("HEATCHECK_API_URL", "http://localhost:8081")
SEED_PATH = Path(__file__).resolve().parents[1] / "agent-evals" / "fixtures" / "week_2020_05_25_seed.json"


def _post_json(url: str, body: dict, token: str | None = None) -> dict:
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    # Obtain short-lived ADMIN dev token from core-api-demo (SPRING_PROFILES_ACTIVE=dev)
    tok_resp = _post_json(
        f"{BASE_URL}/v1/dev/token",
        {"username": "demo-seeder", "role": "ADMIN"},
    )
    token = tok_resp["token"]

    # Filter out synthetic adversarial family 0999999
    real_scores = [
        s for s in seed["weekly_scores"] if s["family_id"] != "0999999"
    ]

    # Build NDJSON for pinned week 2020-05-25 plus an in-sample week 2020-04-20 for top 10
    lines = [json.dumps(s) for s in real_scores]
    for s in real_scores[:10]:
        insample_row = dict(s)
        insample_row["week_start"] = "2020-04-20"
        insample_row["calibrated_prob"] = round(max(0.05, float(s["calibrated_prob"]) * 0.72), 4)
        insample_row["raw_score"] = round(float(s["raw_score"]) * 0.72, 4)
        lines.append(json.dumps(insample_row))

    ndjson = "\n".join(lines) + "\n"
    req = urllib.request.Request(
        f"{BASE_URL}/v1/admin/scoring-runs/import?dataCutoff=2020-05-25",
        data=ndjson.encode("utf-8"),
        headers={
            "Content-Type": "application/x-ndjson",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    print(f"Imported {result['importedRows']} score rows for {result['modelVersion']}")

    complete = _post_json(
        f"{BASE_URL}/v1/admin/scoring-runs/2020-05-25/complete",
        {},
        token=token,
    )
    print(f"Completed scoring run: {complete}")


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
        print(f"Demo seeding failed: {exc}", file=sys.stderr)
        sys.exit(1)
