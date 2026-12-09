from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from heatcheck_ml.ingest import (
    ensure_raw_data,
    ingest_hm_to_parquet,
    profile_curated_parquet,
)


def _write_synthetic_hm_csvs(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "transactions_train.csv").write_text(
        "\n".join(
            [
                "t_dat,customer_id,article_id,price,sales_channel_id",
                "2020-01-05,cust_1,0706016001,0.050,2",
                "2020-01-12,cust_2,0706016002,0.045,1",
                "2020-02-02,cust_1,0706016001,0.040,2",
                "2020-02-10,cust_2,0800001001,0.030,1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (raw_dir / "articles.csv").write_text(
        "\n".join(
            [
                "article_id,product_code,prod_name,product_type_name,product_group_name,"
                "colour_group_name,department_name,index_name,section_name,garment_group_name",
                "0706016001,0706016,Jade HW Skinny Denim TRS,Trousers,Garment Lower body,"
                "Black,Trousers,Divided,Divided Collection,Trousers",
                "0706016002,0706016,Jade HW Skinny Denim TRS,Trousers,Garment Lower body,"
                "Blue,Trousers,Divided,Divided Collection,Trousers",
                "0800001001,0800001,Basic Tee,T-shirt,Garment Upper body,"
                "White,Jersey Basic,Ladieswear,Womens Everyday Basics,Jersey Basic",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (raw_dir / "customers.csv").write_text(
        "\n".join(
            [
                "customer_id,FN,Active,club_member_status,fashion_news_frequency,age,postal_code",
                "cust_1,1.0,1.0,ACTIVE,Regularly,29,abc123",
                "cust_2,,,PRE-CREATE,NONE,,def456",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_ingest_converts_csvs_to_typed_partitioned_parquet(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "curated"
    _write_synthetic_hm_csvs(raw_dir)

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=out_dir)

    assert (out_dir / "articles.parquet").exists()
    assert (out_dir / "customers.parquet").exists()
    assert (out_dir / "transactions" / "year_month=2020-01").is_dir()
    assert (out_dir / "transactions" / "year_month=2020-02").is_dir()

    con = duckdb.connect()
    try:
        tx_rows = con.execute(
            f"SELECT COUNT(*), MIN(t_dat), MAX(t_dat) "
            f"FROM read_parquet('{(out_dir / 'transactions').as_posix()}/**/*.parquet', "
            f"hive_partitioning=true)"
        ).fetchone()
        assert tx_rows is not None
        assert tx_rows[0] == 4
        assert str(tx_rows[1]) == "2020-01-05"
        assert str(tx_rows[2]) == "2020-02-10"

        # Leading zeros on article_id and product_code must be preserved as strings
        articles_parquet = (out_dir / "articles.parquet").as_posix()
        art_ids = [
            row[0]
            for row in con.execute(
                f"SELECT article_id FROM read_parquet('{articles_parquet}') ORDER BY article_id"
            ).fetchall()
        ]
        assert art_ids == ["0706016001", "0706016002", "0800001001"]
    finally:
        con.close()


def test_ingest_is_idempotent_on_rerun(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "curated"
    _write_synthetic_hm_csvs(raw_dir)

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=out_dir)
    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=out_dir)

    con = duckdb.connect()
    try:
        tx_glob = f"{(out_dir / 'transactions').as_posix()}/**/*.parquet"
        count = con.execute(
            f"SELECT COUNT(*) FROM read_parquet('{tx_glob}', hive_partitioning=true)"
        ).fetchone()
        assert count is not None
        assert count[0] == 4
    finally:
        con.close()


def test_profile_reports_row_counts_date_range_and_null_rates(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    out_dir = tmp_path / "curated"
    profile_path = out_dir / "profile.json"
    _write_synthetic_hm_csvs(raw_dir)

    ingest_hm_to_parquet(raw_dir=raw_dir, out_dir=out_dir)
    profile = profile_curated_parquet(curated_dir=out_dir, output_path=profile_path)

    assert profile_path.exists()
    loaded = json.loads(profile_path.read_text(encoding="utf-8"))
    assert loaded == profile

    assert profile["tables"]["transactions"]["row_count"] == 4
    assert profile["tables"]["transactions"]["date_range"] == {
        "min": "2020-01-05",
        "max": "2020-02-10",
    }
    assert profile["tables"]["articles"]["row_count"] == 3
    assert profile["tables"]["articles"]["distinct_families"] == 2
    assert profile["tables"]["articles"]["distinct_variants"] == 3
    assert profile["tables"]["customers"]["row_count"] == 2
    assert profile["tables"]["customers"]["null_rates"]["age"] == pytest.approx(0.5)
    assert profile["tables"]["customers"]["null_rates"]["customer_id"] == pytest.approx(0.0)


def test_ensure_raw_data_raises_clear_error_without_kaggle_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_dir = tmp_path / "missing_raw"
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "no_kaggle_dir"))

    with pytest.raises(RuntimeError, match="Kaggle credentials"):
        ensure_raw_data(raw_dir=raw_dir)


def test_has_kaggle_credentials_supports_api_token_and_access_token_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from heatcheck_ml.ingest import _has_kaggle_credentials

    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path))
    assert not _has_kaggle_credentials()

    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_dummy_token")
    assert _has_kaggle_credentials()

    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    (tmp_path / "access_token").write_text("KGAT_dummy_token\n", encoding="utf-8")
    assert _has_kaggle_credentials()
