from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from heatcheck_ml.ingest import ingest_hm_to_parquet
from heatcheck_ml.labels import LabelConfig, build_family_week_labels


def _write_label_fixture(raw_dir: Path) -> None:
    """Create 20 ISO weeks covering colorway mix, channel mix, noise dip, and off-cycle onset."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)

    articles_rows = [
        "article_id,product_code,prod_name,product_type_name,product_group_name,"
        "colour_group_name,department_name,index_name,section_name,garment_group_name",
        "0100001001,0100001,Mix Shirt,Shirt,Upper,Black,Dept,Idx,Sec,Grp",
        "0100001002,0100001,Mix Shirt,Shirt,Upper,White,Dept,Idx,Sec,Grp",
        "0200001001,0200001,Noise Tee,T-shirt,Upper,Blue,Dept,Idx,Sec,Grp",
        "0300001001,0300001,Markdown Hoodie,Hoodie,Upper,Grey,Dept,Idx,Sec,Grp",
        "0400001001,0400001,Channel Jacket,Jacket,Upper,Green,Dept,Idx,Sec,Grp",
        # Extra stable market-anchor families so market_pi stays near 1.0 when 0300001 drops
        "0500001001,0500001,Anchor Pant A,Trousers,Lower,Black,Dept,Idx,Sec,Grp",
        "0600001001,0600001,Anchor Pant B,Trousers,Lower,Navy,Dept,Idx,Sec,Grp",
        "0700001001,0700001,Anchor Pant C,Trousers,Lower,Beige,Dept,Idx,Sec,Grp",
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

        # Family 0100001: colorway mix shift, NO price cut on either variant
        a1_units = 8 if w < 10 else 2
        a2_units = 2 if w < 10 else 8
        for i in range(a1_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0100001001,0.100,2")
        for i in range(a2_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0100001002,0.050,2")

        # Family 0200001: single-week dip at week 10 only -> rejected by 2-week persistence
        noise_price = 0.080 if w == 10 else 0.100
        for i in range(6):
            tx_rows.append(f"{day},c{(i % 2) + 1},0200001001,{noise_price:.3f},1")

        # Family 0300001: sustained off-cycle markdown starting week 12
        if w == 12:
            md_price = 0.075
        elif w == 13:
            md_price = 0.080
        elif w in (14, 15):
            md_price = 0.075
        else:
            md_price = 0.100
        for i in range(6):
            tx_rows.append(f"{day},c{(i % 2) + 1},0300001001,{md_price:.3f},2")

        # Family 0400001: channel mix shift (store=0.100, online=0.070), NO price cut in either
        store_units = 8 if w < 10 else 2
        online_units = 2 if w < 10 else 8
        for i in range(store_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0400001001,0.100,1")
        for i in range(online_units):
            tx_rows.append(f"{day},c{(i % 2) + 1},0400001001,0.070,2")

        # Stable market anchor families (large volume at constant price 0.100)
        for anchor in ("0500001001", "0600001001", "0700001001"):
            for i in range(20):
                tx_rows.append(f"{day},c{(i % 2) + 1},{anchor},0.100,2")

    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")


def test_pi_ignores_colorway_mix_channel_mix_and_single_week_noise(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_labels.parquet"
    _write_label_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    build_family_week_labels(curated_dir=curated_dir, out_path=out_path, config=LabelConfig())
    assert out_path.is_file()

    con = duckdb.connect()
    try:
        # Both colorway-mix (0100001) and channel-mix (0400001) families keep raw_pi == 1.0
        for fam in ("0100001", "0400001"):
            rows = con.execute(
                f"""
                SELECT
                    MIN(raw_price_index),
                    MAX(raw_price_index),
                    SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)
                FROM read_parquet('{out_path.as_posix()}')
                WHERE family_id = '{fam}' AND raw_price_index IS NOT NULL
                """
            ).fetchone()
            assert rows is not None
            assert rows[0] == pytest.approx(1.0, abs=1e-6)
            assert rows[1] == pytest.approx(1.0, abs=1e-6)
            assert rows[2] == 0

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


def test_market_wide_seasonal_sale_cancels_out_of_relative_price_index(tmp_path: Path) -> None:
    """When ALL families drop 20% together in a seasonal sale, rel_pi stays ~1.0 (0 onsets)."""
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_labels.parquet"
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)

    (raw_dir / "articles.csv").write_text(
        "article_id,product_code,prod_name,product_type_name,product_group_name,"
        "colour_group_name,department_name,index_name,section_name,garment_group_name\n"
        "0100001001,0100001,Item A,Tee,Upper,Black,D,I,S,G\n"
        "0200001001,0200001,Item B,Tee,Upper,White,D,I,S,G\n"
        "0300001001,0300001,Item C,Tee,Upper,Blue,D,I,S,G\n",
        encoding="utf-8",
    )
    (raw_dir / "customers.csv").write_text(
        "customer_id,FN,Active,club_member_status,fashion_news_frequency,age,postal_code\n"
        "c1,1.0,1.0,ACTIVE,Regularly,30,p1\n",
        encoding="utf-8",
    )
    tx_rows = ["t_dat,customer_id,article_id,price,sales_channel_id"]
    for w in range(16):
        day = (start_monday + timedelta(weeks=w, days=1)).isoformat()
        # Market-wide 20% promo in weeks 10 and 11 across ALL families
        price = 0.080 if w in (10, 11) else 0.100
        for art in ("0100001001", "0200001001", "0300001001"):
            for _ in range(8):
                tx_rows.append(f"{day},c1,{art},{price:.3f},2")
    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)
    build_family_week_labels(curated_dir=curated_dir, out_path=out_path, config=LabelConfig())

    con = duckdb.connect()
    try:
        res = con.execute(
            f"""
            SELECT
                MIN(price_index),
                MAX(price_index),
                SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)
            FROM read_parquet('{out_path.as_posix()}')
            WHERE price_index IS NOT NULL
            """
        ).fetchone()
        assert res is not None
        assert res[0] == pytest.approx(1.0, abs=1e-6)
        assert res[1] == pytest.approx(1.0, abs=1e-6)
        assert res[2] == 0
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

    assert by_week[w(12)][0] is True  # is_markdown_week
    assert by_week[w(12)][1] is True  # is_onset_week
    assert by_week[w(13)][1] is False
    assert by_week[w(14)][1] is False
    assert by_week[w(15)][1] is False

    assert by_week[w(7)][2] is False
    assert by_week[w(8)][2] is True
    assert by_week[w(12)][2] is False

    assert by_week[w(8)][3:] == (0, 1, 1)
    assert by_week[w(10)][3:] == (1, 1, 1)
    # Right-censoring drops final N + 1 weeks (persistence check needs w + N + 1):
    # max_week is w(19) -> y_2w censored for w(17..19), y_4w for w(15..19), y_6w for w(13..19)
    assert by_week[w(19)][3:] == (None, None, None)
    assert by_week[w(16)][3] == 0  # 3 weeks before w(19) -> y_2w uncensored
    assert by_week[w(17)][3] is None  # 2 weeks before w(19) -> y_2w censored (needs w+3)
    assert by_week[w(14)][4] == 0  # 5 weeks before w(19) -> y_4w uncensored
    assert by_week[w(15)][4] is None  # 4 weeks before w(19) -> y_4w censored (needs w+5)
    assert by_week[w(12)][5] == 0 or by_week[w(12)][5] == 1  # 7 weeks before w(19) -> uncensored
    assert by_week[w(13)][5] is None  # 6 weeks before w(19) -> y_6w censored (needs w+7)


def test_labels_enforce_8_week_minimum_history_for_onsets(tmp_path: Path) -> None:
    """A family with < 8 weeks of history must never be labeled as a markdown or onset week."""
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_labels.parquet"
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)

    (raw_dir / "articles.csv").write_text(
        "article_id,product_code,prod_name,product_type_name,product_group_name,"
        "colour_group_name,department_name,index_name,section_name,garment_group_name\n"
        "0900001001,0900001,Early Drop Tee,Tee,Upper,Black,D,I,S,G\n"
        "0900002001,0900002,Anchor Coat,Coat,Upper,Navy,D,I,S,G\n",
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
        # Early Drop Tee drops 30% in weeks 3 and 4 (weeks_since_first_sale < 8)
        early_price = 0.070 if w in (3, 4) else 0.100
        for _ in range(6):
            tx_rows.append(f"{day},c1,0900001001,{early_price:.3f},2")
        for _ in range(30):
            tx_rows.append(f"{day},c1,0900002001,0.100,2")
    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)
    build_family_week_labels(curated_dir=curated_dir, out_path=out_path, config=LabelConfig())

    con = duckdb.connect()
    try:
        early_flags = con.execute(
            f"""
            SELECT
                SUM(CASE WHEN is_markdown_week THEN 1 ELSE 0 END),
                SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0900001' AND weeks_since_first_sale < 8
            """
        ).fetchone()
        assert early_flags == (0, 0)
    finally:
        con.close()
