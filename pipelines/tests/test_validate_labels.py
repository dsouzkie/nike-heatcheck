from __future__ import annotations

from pathlib import Path

from test_labels import _write_label_fixture

from heatcheck_ml.ingest import ingest_hm_to_parquet
from heatcheck_ml.labels import LabelConfig, build_family_week_labels
from heatcheck_ml.validate_labels import generate_label_validation_report


def test_validate_labels_generates_figures_and_markdown_report(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    labels_path = tmp_path / "features" / "family_week_labels.parquet"
    figures_dir = tmp_path / "docs" / "figures" / "phase-1"
    report_path = tmp_path / "docs" / "label-validation.md"

    _write_label_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)
    build_family_week_labels(curated_dir=curated_dir, out_path=labels_path, config=LabelConfig())

    summary = generate_label_validation_report(
        curated_dir=curated_dir,
        labels_path=labels_path,
        figures_dir=figures_dir,
        report_path=report_path,
        sample_families=3,
    )

    assert (figures_dir / "onset_seasonality.png").is_file()
    assert (figures_dir / "sample_20_families.png").is_file()
    assert report_path.is_file()
    assert len(summary["sensitivity"]) == 3
    for entry in summary["sensitivity"]:
        assert len(entry["top_5_peaks"]) <= 5
        assert len(entry["top_5_peaks"]) > 0
    report_text = report_path.read_text(encoding="utf-8")
    assert "Market-Adjusted Onsets" in report_text
    assert "Top-5 Peak Weeks by Threshold" in report_text
    assert "0.80 / 0.85" in report_text
    assert "0.85 / 0.90" in report_text
    assert "0.90 / 0.95" in report_text
    assert "onset_seasonality.png" in report_text
