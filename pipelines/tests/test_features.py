from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from heatcheck_ml.features import FEATURE_COLUMNS, build_family_week_features
from heatcheck_ml.ingest import ingest_hm_to_parquet


def _write_feature_fixture(raw_dir: Path) -> None:
    """Create 14 ISO weeks with 2 peer families in the same product_type_name."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    start_monday = date(2020, 1, 6)

    (raw_dir / "articles.csv").write_text(
        "\n".join(
            [
                "article_id,product_code,prod_name,product_type_name,product_group_name,"
                "colour_group_name,department_name,index_name,section_name,garment_group_name",
                "0500001001,0500001,Core Runner,Sneakers,Shoes,Black,D,I,S,G",
                "0500001002,0500001,Core Runner,Sneakers,Shoes,White,D,I,S,G",
                "0500002001,0500002,Peer Runner,Sneakers,Shoes,Red,D,I,S,G",
                "0500003001,0500003,Anchor Boot,Boots,Shoes,Brown,D,I,S,G",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    (raw_dir / "customers.csv").write_text(
        "\n".join(
            [
                "customer_id,FN,Active,club_member_status,fashion_news_frequency,age,postal_code",
                "c1,1.0,1.0,ACTIVE,Regularly,20,p1",
                "c2,1.0,1.0,ACTIVE,Regularly,40,p2",
                "c3,1.0,1.0,ACTIVE,Regularly,30,p3",
                "c4,1.0,1.0,ACTIVE,Regularly,50,p4",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    tx_rows = ["t_dat,customer_id,article_id,price,sales_channel_id"]
    for w in range(14):
        day = (start_monday + timedelta(weeks=w, days=2)).isoformat()

        # Family 0500001:
        # Weeks 0..7: 4 units/week of 0500001001 (c1, c2 online), price 0.10
        # Weeks 8..13: 2 units/week of 0500001001 + 2 units/week of NEW variant 0500001002
        #              (c1 repeat, c3 new at w=8, c4 new at w=9), half store / half online
        if w < 8:
            for cust in ("c1", "c1", "c2", "c2"):
                tx_rows.append(f"{day},{cust},0500001001,0.100,2")
        else:
            tx_rows.append(f"{day},c1,0500001001,0.100,2")
            tx_rows.append(f"{day},c2,0500001001,0.100,1")
            buyer_new = "c3" if w == 8 else "c4"
            tx_rows.append(f"{day},{buyer_new},0500001002,0.080,2")
            tx_rows.append(f"{day},c1,0500001002,0.080,1")

        # Peer family 0500002: drops to off-cycle markdown at week 9 (0.075) and week 10 (0.080)
        peer_price = 0.075 if w == 9 else (0.080 if w == 10 else 0.100)
        for _ in range(5):
            tx_rows.append(f"{day},c1,0500002001,{peer_price:.3f},2")

        # Anchor family in another product_type_name so market_pi stays ~1.0
        for _ in range(30):
            tx_rows.append(f"{day},c1,0500003001,0.100,2")

    (raw_dir / "transactions_train.csv").write_text("\n".join(tx_rows) + "\n", encoding="utf-8")


def test_features_include_all_spec_columns_and_expected_values(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    curated_dir = tmp_path / "curated"
    out_path = tmp_path / "features" / "family_week_features.parquet"
    _write_feature_fixture(raw_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=curated_dir)

    build_family_week_features(curated_dir=curated_dir, out_path=out_path)
    assert out_path.is_file()

    con = duckdb.connect()
    try:
        cols = [
            row[0]
            for row in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{out_path.as_posix()}')"
            ).fetchall()
        ]
        for expected_col in FEATURE_COLUMNS:
            assert expected_col in cols, f"Missing feature column: {expected_col}"

        w8 = date(2020, 1, 6) + timedelta(weeks=8)
        w10 = date(2020, 1, 6) + timedelta(weeks=10)

        row_w8 = con.execute(
            f"""
            SELECT units_w, units_4w, units_8w, velocity_ratio,
                   active_variants, variant_new_count, top_variant_share,
                   new_buyer_ratio, repeat_buyer_ratio, online_share,
                   peer_markdown_rate
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0500001' AND week_start = DATE '{w8.isoformat()}'
            """
        ).fetchone()
        assert row_w8 is not None
        assert row_w8[0] == 4  # units_w
        assert row_w8[1] == 16  # units_4w
        assert row_w8[2] == 32  # units_8w
        assert row_w8[3] == pytest.approx(1.0)  # velocity_ratio = 16 / 16
        assert row_w8[4] == 2  # active_variants (0500001001 + 0500001002)
        assert row_w8[5] == 1  # variant_new_count (0500001002 first sold in w8)
        assert 0.0 < row_w8[6] <= 1.0  # top_variant_share (HHI)
        # In w8 buyers are {c1, c2, c3}; only c3 is new -> 1/3 new, 2/3 repeat
        assert row_w8[7] == pytest.approx(1.0 / 3.0)
        assert row_w8[8] == pytest.approx(2.0 / 3.0)
        assert row_w8[9] == pytest.approx(0.5)  # 2 online, 2 store
        # Peer 0500002 has not dropped yet in w8 -> peer_markdown_rate == 0.0
        assert row_w8[10] == pytest.approx(0.0)

        # In w10, peer 0500002 is confirmed in markdown (w9=0.80 <= 0.85, w10=0.85 <= 0.90)
        peer_w10 = con.execute(
            f"""
            SELECT peer_markdown_rate
            FROM read_parquet('{out_path.as_posix()}')
            WHERE family_id = '0500001' AND week_start = DATE '{w10.isoformat()}'
            """
        ).fetchone()
        assert peer_w10 is not None
        assert peer_w10[0] == pytest.approx(1.0)
    finally:
        con.close()
