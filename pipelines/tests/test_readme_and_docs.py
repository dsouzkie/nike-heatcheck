"""Phase 8 traceability tests for README.md, ADR index, interview prep, and walkthrough."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
README_PATH = REPO_ROOT / "README.md"
BASELINE_PATH = REPO_ROOT / "metrics" / "baseline.json"
ADR_DIR = REPO_ROOT / "docs" / "adr"
ADR_INDEX_PATH = ADR_DIR / "README.md"
INTERVIEW_PREP_PATH = REPO_ROOT / "docs" / "interview-prep.md"
WALKTHROUGH_8_PATH = REPO_ROOT / "docs" / "walkthrough" / "phase-8.md"

REQUIRED_DISCLAIMER = (
    "HeatCheck is an independent portfolio project, not affiliated with Nike, Inc. "
    "Built on public H&M data for non-commercial, academic use."
)

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _local_links(md_text: str) -> list[str]:
    links: list[str] = []
    for raw in MD_LINK_RE.findall(md_text):
        target = raw.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        links.append(target)
    return links


def test_readme_has_disclaimer_and_no_stale_measured_tbds() -> None:
    text = README_PATH.read_text(encoding="utf-8")
    first_screen = "\n".join(text.splitlines()[:15])
    assert REQUIRED_DISCLAIMER in first_screen, "Disclaimer must appear on README first screen"
    footer = "\n".join(text.splitlines()[-5:])
    assert REQUIRED_DISCLAIMER in footer, "Disclaimer must appear in README footer"

    for stale in (
        "TBD (measure in Phase 2)",
        "TBD (measure in Phase 5)",
        "TBD (measure in Phase 7)",
    ):
        assert stale not in text, f"Stale placeholder still in README.md: {stale}"


def test_readme_links_all_resolve_on_disk() -> None:
    text = README_PATH.read_text(encoding="utf-8")
    links = _local_links(text)
    assert len(links) >= 12, f"Expected full doc index in README.md, found only {len(links)} links"
    missing = [rel for rel in links if not (REPO_ROOT / rel).exists()]
    assert not missing, f"Broken local links in README.md: {missing}"


def test_readme_hero_numbers_trace_to_baseline_json() -> None:
    text = README_PATH.read_text(encoding="utf-8")
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    val = baseline["validation_v2_posthoc"]
    holdout = baseline["holdout_v1_frozen"]

    expected_tokens = [
        f"{val['pr_auc']:.4f}",
        f"{val['precision_at_50']:.4f}",
        f"{val['median_lead_time_weeks']:.1f}",
        f"{holdout['pr_auc']:.4f}",
        f"{holdout['precision_at_50']:.4f}",
        "4.53 ms",
        "3.28 ms",
    ]
    missing = [tok for tok in expected_tokens if tok not in text]
    assert not missing, f"README.md missing baseline/perf verified tokens: {missing}"


def test_adr_index_covers_every_adr() -> None:
    assert ADR_INDEX_PATH.exists(), "docs/adr/README.md must exist"
    index_text = ADR_INDEX_PATH.read_text(encoding="utf-8")
    adr_files = sorted(p.name for p in ADR_DIR.glob("0*.md"))
    assert len(adr_files) >= 29, f"Expected >= 29 ADRs, found {len(adr_files)}"
    missing = [name for name in adr_files if name not in index_text]
    assert not missing, f"docs/adr/README.md missing ADRs: {missing}"


def test_interview_prep_and_phase8_walkthrough_exist_and_are_honest() -> None:
    assert INTERVIEW_PREP_PATH.exists(), "docs/interview-prep.md must exist"
    prep = INTERVIEW_PREP_PATH.read_text(encoding="utf-8")
    required_sections = [
        "2-Minute Pitch",
        "Java Core",
        "Leakage",
        "CAP",
        "Rate Limiter",
        "Load Test",
        "Agent",
        "Behavioral",
        "Resume Bullets",
    ]
    missing = [s for s in required_sections if s.lower() not in prep.lower()]
    assert not missing, f"docs/interview-prep.md missing sections: {missing}"
    assert "validated, not deployed" in prep.lower(), "Must state IaC is validated, not deployed"

    assert WALKTHROUGH_8_PATH.exists(), "docs/walkthrough/phase-8.md must exist"
