from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

import duckdb
from test_features import _write_feature_fixture

from heatcheck_ml.features import FEATURE_COLUMNS, build_family_week_features
from heatcheck_ml.ingest import ingest_hm_to_parquet


def _values_match(a: object, b: object) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def test_no_temporal_leakage_against_truncated_transactions(tmp_path: Path) -> None:
    """Every feature at (family_id, week_start) must equal recomputation with t_dat <= week_end."""
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    full_out = tmp_path / "features" / "full.parquet"
    _write_feature_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    build_family_week_features(curated_dir=curated_dir, out_path=full_out)

    # Check multiple cutoff weeks including week 9 (right before peer markdown confirms in week 10)
    start_monday = date(2020, 1, 6)
    sample_weeks = [start_monday + timedelta(weeks=idx) for idx in (5, 8, 9, 10, 12)]
    col_sql = ", ".join(FEATURE_COLUMNS)

    con = duckdb.connect()
    try:
        for wk in sample_weeks:
            week_end = (wk + timedelta(days=6)).isoformat()
            trunc_out = tmp_path / "features" / f"trunc_{wk.isoformat()}.parquet"
            build_family_week_features(
                curated_dir=curated_dir,
                out_path=trunc_out,
                max_t_dat=week_end,
            )

            full_rows = con.execute(
                f"""
                SELECT family_id, {col_sql}
                FROM read_parquet('{full_out.as_posix()}')
                WHERE week_start = DATE '{wk.isoformat()}'
                ORDER BY family_id
                """
            ).fetchall()

            trunc_rows = con.execute(
                f"""
                SELECT family_id, {col_sql}
                FROM read_parquet('{trunc_out.as_posix()}')
                WHERE week_start = DATE '{wk.isoformat()}'
                ORDER BY family_id
                """
            ).fetchall()

            assert len(full_rows) == len(trunc_rows) and len(full_rows) > 0
            for full_row, trunc_row in zip(full_rows, trunc_rows, strict=True):
                assert full_row[0] == trunc_row[0]
                for col_name, full_val, trunc_val in zip(
                    FEATURE_COLUMNS, full_row[1:], trunc_row[1:], strict=True
                ):
                    assert _values_match(full_val, trunc_val), (
                        f"Leakage detected in '{col_name}' at week {wk} for family {full_row[0]}: "
                        f"full={full_val!r} vs truncated={trunc_val!r}"
                    )
    finally:
        con.close()


def test_feature_columns_exclude_all_label_targets() -> None:
    forbidden = {
        "is_markdown_week",
        "is_onset_week",
        "is_eligible",
        "y_2w",
        "y_4w",
        "y_6w",
    }
    assert forbidden.isdisjoint(set(FEATURE_COLUMNS))
