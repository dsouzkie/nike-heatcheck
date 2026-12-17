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


def test_market_price_index_has_zero_future_leakage(tmp_path: Path) -> None:
    """A 40% market-wide crash in week t+1 must not alter market_price_index or pi_w at week t."""
    from heatcheck_ml.labels import LabelConfig, build_labels_sql

    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)

    (raw_dir / "articles.csv").write_text(
        "article_id,product_code,prod_name,product_type_name,product_group_name,"
        "colour_group_name,department_name,index_name,section_name,garment_group_name\n"
        "0100001001,0100001,Item A,Tee,Upper,Black,D,I,S,G\n"
        "0200001001,0200001,Item B,Tee,Upper,White,D,I,S,G\n",
        encoding="utf-8",
    )
    (raw_dir / "customers.csv").write_text(
        "customer_id,FN,Active,club_member_status,fashion_news_frequency,age,postal_code\n"
        "c1,1.0,1.0,ACTIVE,Regularly,30,p1\n",
        encoding="utf-8",
    )
    tx_rows = ["t_dat,customer_id,article_id,price,sales_channel_id"]
    for w in range(12):
        day = (start_monday + timedelta(weeks=w, days=1)).isoformat()
        # Week 10 has a 40% market-wide crash across all families
        price_a = 0.060 if w >= 10 else 0.100
        price_b = 0.060 if w >= 10 else 0.100
        for _ in range(10):
            tx_rows.append(f"{day},c1,0100001001,{price_a:.3f},2")
            tx_rows.append(f"{day},c1,0200001001,{price_b:.3f},2")
    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    wk_t = start_monday + timedelta(weeks=9)
    week_end_t = (wk_t + timedelta(days=6)).isoformat()

    con = duckdb.connect()
    try:
        full_sql = build_labels_sql(curated_dir=curated_dir, config=LabelConfig())
        trunc_sql = build_labels_sql(
            curated_dir=curated_dir, config=LabelConfig(), max_t_dat=week_end_t
        )
        full_mkt = con.execute(
            f"SELECT family_id, raw_price_index, market_price_index, price_index "
            f"FROM ({full_sql}) WHERE week_start = DATE '{wk_t.isoformat()}' ORDER BY family_id"
        ).fetchall()
        trunc_mkt = con.execute(
            f"SELECT family_id, raw_price_index, market_price_index, price_index "
            f"FROM ({trunc_sql}) WHERE week_start = DATE '{wk_t.isoformat()}' ORDER BY family_id"
        ).fetchall()
        assert len(full_mkt) == 2
        for f_row, t_row in zip(full_mkt, trunc_mkt, strict=True):
            assert f_row[0] == t_row[0]
            for fv, tv in zip(f_row[1:], t_row[1:], strict=True):
                assert _values_match(fv, tv)
    finally:
        con.close()
