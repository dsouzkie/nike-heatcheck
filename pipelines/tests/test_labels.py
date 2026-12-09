from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from heatcheck_ml.ingest import ingest_hm_to_parquet
from heatcheck_ml.labels import LabelConfig, build_family_week_labels


def _write_label_fixture(raw_dir: Path) -> None:
    """Create 20 ISO weeks of synthetic H&M data covering mix shift, noise dip, and true onset."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)  # ISO week 2 of 2020 (Monday)

    articles_rows = [
        "article_id,product_code,prod_name,product_type_name,product_group_name,"
        "colour_group_name,department_name,index_name,section_name,garment_group_name",
        "0100001001,0100001,Mix Shirt,Shirt,Upper,Black,Dept,Idx,Sec,Grp",
        "0100001002,0100001,Mix Shirt,Shirt,Upper,White,Dept,Idx,Sec,Grp",
        "0200001001,0200001,Noise Tee,T-shirt,Upper,Blue,Dept,Idx,Sec,Grp",
        "0300001001,0300001,Markdown Hoodie,Hoodie,Upper,Grey,Dept,Idx,Sec,Grp",
    ]
    (raw_dir / "articles.csv").write_text("\n".join(articles_rows) + "\n", encoding="utf-8")

    (raw_dir / "customers.csv").write_text(
        "customer_id,FN,Active,club_member_status,fashion_news_frequency,age,postal_code\n"
        "c1,1.0,1.0,ACTIVE,Regularly,30,p1\n"
        "c2,1.0,1.0,ACTIVE,Regularly,25,p2\n",
        encoding="utf-8",
    )

    tx_rows = ["t_dat,customer_id,article_id,price,sales_channel_id"]
    for w in range(20):
        day = (start_monday + timedelta(weeks=w, days=1)).isoformat()

        # Family 0100001 (mix shift, NO price cut on either variant)
        a1_units = 8 if w < 10 else 2
        a2_units = 2 if w < 10 else 8
        for i in range(a1_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0100001001,0.100,2")
        for i in range(a2_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0100001002,0.050,2")

        # Family 0200001 (single-week dip at week 10 only -> should NOT be markdown)
        noise_price = 0.080 if w == 10 else 0.100
        for i in range(6):
            tx_rows.append(f"{day},c{(i % 2) + 1},0200001001,{noise_price:.3f},1")

        # Family 0300001 (sustained markdown starting week 12: 0.080, 0.085, 0.080, 0.080)
        if w == 12:
            md_price = 0.080
        elif w == 13:
            md_price = 0.085
        elif w in (14, 15):
            md_price = 0.080
        else:
            md_price = 0.100
        for i in range(6):
            tx_rows.append(f"{day},c{(i % 2) + 1},0300001001,{md_price:.3f},2")

    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")


def test_like_for_like_pi_ignores_colorway_mix_shift_and_single_week_noise(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_labels.parquet"
    _write_label_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    build_family_week_labels(curated_dir=curated_dir, out_path=out_path, config=LabelConfig())
    assert out_path.is_file()

    con = duckdb.connect()
    try:
        # Family 0100001: colorway mix shifted at week 10, but PI stays ~1.0 and 0 onsets
        mix_rows = con.execute(
            f"""
            SELECT
                MIN(price_index),
                MAX(price_index),
                SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0100001' AND price_index IS NOT NULL
            """
        ).fetchone()
        assert mix_rows is not None
        assert mix_rows[0] == pytest.approx(1.0, abs=1e-6)
        assert mix_rows[1] == pytest.approx(1.0, abs=1e-6)
        assert mix_rows[2] == 0

        # Family 0200001: single-week dip at week 10 rejected by 2-week persistence
        noise_onsets = con.execute(
            f"""
            SELECT SUM(CASE WHEN is_markdown_week THEN 1 ELSE 0 END),
                   SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0200001'
            """
        ).fetchone()
        assert noise_onsets == (0, 0)
    finally:
        con.close()


def test_sustained_markdown_onset_cooldown_horizons_and_eligibility(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_labels.parquet"
    _write_label_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    build_family_week_labels(curated_dir=curated_dir, out_path=out_path, config=LabelConfig())

    start_monday = date(2020, 1, 6)
    w = lambda idx: start_monday + timedelta(weeks=idx)  # noqa: E731

    con = duckdb.connect()
    try:
        rows = con.execute(
            f"""
            SELECT week_start, is_markdown_week, is_onset_week, is_eligible, y_2w, y_4w, y_6w
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0300001'
            ORDER BY week_start
            """
        ).fetchall()
    finally:
        con.close()

    by_week = {row[0]: row[1:] for row in rows}

    # Onset is strictly week 12; cooldown suppresses weeks 13, 14, 15
    assert by_week[w(12)][0] is True  # is_markdown_week
    assert by_week[w(12)][1] is True  # is_onset_week
    assert by_week[w(13)][1] is False
    assert by_week[w(14)][1] is False
    assert by_week[w(15)][1] is False

    # Eligibility: < 8 weeks history excluded; week 12 (already in markdown) excluded
    assert by_week[w(7)][2] is False
    assert by_week[w(8)][2] is True
    assert by_week[w(12)][2] is False

    # Forward horizons relative to onset at week 12:
    # week 8 -> 4 weeks ahead -> y_2w=0, y_4w=1, y_6w=1
    assert by_week[w(8)][3:] == (0, 1, 1)
    # week 10 -> 2 weeks ahead -> y_2w=1, y_4w=1, y_6w=1
    assert by_week[w(10)][3:] == (1, 1, 1)
    # week 19 (last week) -> right-censored for all horizons
    assert by_week[w(19)][3:] == (None, None, None)
    # week 16 (3 weeks before max week 19) -> y_2w defined, y_4w/y_6w censored
    assert by_week[w(16)][3] == 0
    assert by_week[w(16)][4] is None
    assert by_week[w(16)][5] is None
