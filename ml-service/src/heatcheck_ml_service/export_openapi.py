"""Export the deterministic OpenAPI contract to ml-service/openapi.json."""

from __future__ import annotations

import json
from pathlib import Path

from heatcheck_ml_service.app import create_app


def main() -> int:
    app = create_app()
    out_path = Path(__file__).resolve().parents[2] / "openapi.json"
    out_path.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote OpenAPI contract to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
