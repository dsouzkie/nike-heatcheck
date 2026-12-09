"""Download (via Kaggle API) and ingest H&M CSVs into typed Parquet using DuckDB."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

import duckdb

COMPETITION_SLUG = "h-and-m-personalized-fashion-recommendations"
REQUIRED_RAW_FILES = ("transactions_train.csv", "articles.csv", "customers.csv")


def _has_kaggle_credentials() -> bool:
    if os.environ.get("KAGGLE_API_TOKEN"):
        return True
    if os.environ.get("KAGGLE_USERNAME") and os.environ.get("KAGGLE_KEY"):
        return True
    config_dir = Path(os.environ.get("KAGGLE_CONFIG_DIR", Path.home() / ".kaggle"))
    return (config_dir / "access_token").is_file() or (config_dir / "kaggle.json").is_file()


def ensure_raw_data(raw_dir: Path, competition: str = COMPETITION_SLUG) -> Path:
    """Ensure required H&M CSV files exist in ``raw_dir``, downloading from Kaggle if missing."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    missing = [name for name in REQUIRED_RAW_FILES if not (raw_dir / name).is_file()]
    if not missing:
        return raw_dir

    if not _has_kaggle_credentials():
        raise RuntimeError(
            "Kaggle credentials not found and raw CSV files are missing "
            f"({', '.join(missing)}). Set KAGGLE_USERNAME and KAGGLE_KEY in your environment "
            "(or create ~/.kaggle/kaggle.json), or place the H&M CSVs directly into "
            f"'{raw_dir}'."
        )

    # Import lazily so environments without Kaggle credentials can still run tests offline.
    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    for filename in missing:
        api.competition_download_file(competition, filename, path=str(raw_dir))
        zip_path = raw_dir / f"{filename}.zip"
        if zip_path.is_file():
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(raw_dir)
            zip_path.unlink()

    return raw_dir


def ingest_hm_to_parquet(raw_dir: Path, out_dir: Path) -> None:
    """Convert raw H&M CSVs to typed Parquet files using DuckDB (idempotent)."""
    for filename in REQUIRED_RAW_FILES:
        path = raw_dir / filename
        if not path.is_file():
            raise FileNotFoundError(f"Expected raw CSV not found: {path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    tx_dir = out_dir / "transactions"
    if tx_dir.exists():
        shutil.rmtree(tx_dir)

    con = duckdb.connect()
    try:
        tx_csv = (raw_dir / "transactions_train.csv").as_posix()
        articles_csv = (raw_dir / "articles.csv").as_posix()
        customers_csv = (raw_dir / "customers.csv").as_posix()

        # Preserve leading zeros on article_id and product_code via explicit VARCHAR types.
        con.execute(
            f"""
            COPY (
                SELECT
                    CAST(t_dat AS DATE) AS t_dat,
                    CAST(customer_id AS VARCHAR) AS customer_id,
                    CAST(article_id AS VARCHAR) AS article_id,
                    CAST(price AS DOUBLE) AS price,
                    CAST(sales_channel_id AS INTEGER) AS sales_channel_id,
                    strftime(CAST(t_dat AS DATE), '%Y-%m') AS year_month
                FROM read_csv(
                    '{tx_csv}',
                    header=true,
                    columns={{
                        't_dat': 'DATE',
                        'customer_id': 'VARCHAR',
                        'article_id': 'VARCHAR',
                        'price': 'DOUBLE',
                        'sales_channel_id': 'INTEGER'
                    }}
                )
            ) TO '{tx_dir.as_posix()}'
            (FORMAT PARQUET, PARTITION_BY (year_month), OVERWRITE_OR_IGNORE)
            """
        )

        articles_out = (out_dir / "articles.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                SELECT
                    CAST(article_id AS VARCHAR) AS article_id,
                    CAST(product_code AS VARCHAR) AS product_code,
                    * EXCLUDE (article_id, product_code)
                FROM read_csv_auto(
                    '{articles_csv}',
                    header=true,
                    types={{'article_id': 'VARCHAR', 'product_code': 'VARCHAR'}}
                )
            ) TO '{articles_out}' (FORMAT PARQUET)
            """
        )

        customers_out = (out_dir / "customers.parquet").as_posix()
        con.execute(
            f"""
            COPY (
                SELECT *
                FROM read_csv_auto(
                    '{customers_csv}',
                    header=true,
                    types={{'customer_id': 'VARCHAR', 'postal_code': 'VARCHAR'}}
                )
            ) TO '{customers_out}' (FORMAT PARQUET)
            """
        )
    finally:
        con.close()


def _compute_null_rates(
    con: duckdb.DuckDBPyConnection, relation_sql: str, row_count: int
) -> dict[str, float]:
    desc_rows = con.execute(f"DESCRIBE SELECT * FROM {relation_sql}").fetchall()
    columns = [str(row[0]) for row in desc_rows]
    if row_count == 0:
        return {col: 0.0 for col in columns}

    exprs = ", ".join(f'SUM(CASE WHEN "{col}" IS NULL THEN 1 ELSE 0 END)' for col in columns)
    null_counts = con.execute(f"SELECT {exprs} FROM {relation_sql}").fetchone()
    if null_counts is None:
        return {col: 0.0 for col in columns}

    return {
        col: round(float(count) / float(row_count), 6)
        for col, count in zip(columns, null_counts, strict=True)
    }


def profile_curated_parquet(curated_dir: Path, output_path: Path | None = None) -> dict[str, Any]:
    """Compute basic profiling stats (row counts, date range, null rates) on curated Parquet."""
    tx_glob = f"{(curated_dir / 'transactions').as_posix()}/**/*.parquet"
    articles_file = (curated_dir / "articles.parquet").as_posix()
    customers_file = (curated_dir / "customers.parquet").as_posix()

    tx_rel = f"read_parquet('{tx_glob}', hive_partitioning=true)"
    articles_rel = f"read_parquet('{articles_file}')"
    customers_rel = f"read_parquet('{customers_file}')"

    con = duckdb.connect()
    try:
        tx_summary = con.execute(
            f"SELECT COUNT(*), MIN(t_dat), MAX(t_dat) FROM {tx_rel}"
        ).fetchone()
        assert tx_summary is not None
        tx_count = int(tx_summary[0])
        tx_min = str(tx_summary[1]) if tx_summary[1] is not None else None
        tx_max = str(tx_summary[2]) if tx_summary[2] is not None else None

        art_summary = con.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT product_code), COUNT(DISTINCT article_id) "
            f"FROM {articles_rel}"
        ).fetchone()
        assert art_summary is not None
        art_count = int(art_summary[0])
        distinct_families = int(art_summary[1])
        distinct_variants = int(art_summary[2])

        cust_summary = con.execute(f"SELECT COUNT(*) FROM {customers_rel}").fetchone()
        assert cust_summary is not None
        cust_count = int(cust_summary[0])

        profile: dict[str, Any] = {
            "tables": {
                "transactions": {
                    "row_count": tx_count,
                    "date_range": {"min": tx_min, "max": tx_max},
                    "null_rates": _compute_null_rates(con, tx_rel, tx_count),
                },
                "articles": {
                    "row_count": art_count,
                    "distinct_families": distinct_families,
                    "distinct_variants": distinct_variants,
                    "null_rates": _compute_null_rates(con, articles_rel, art_count),
                },
                "customers": {
                    "row_count": cust_count,
                    "null_rates": _compute_null_rates(con, customers_rel, cust_count),
                },
            }
        }
    finally:
        con.close()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")

    return profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Ingest H&M CSV files to partitioned Parquet and generate a profiling report."
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--out-dir", type=Path, default=Path("data/curated"))
    parser.add_argument("--profile-out", type=Path, default=Path("data/curated/profile.json"))
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Skip Kaggle API download check and require CSVs to already exist in --raw-dir.",
    )
    args = parser.parse_args(argv)

    if not args.skip_download:
        ensure_raw_data(args.raw_dir)
    ingest_hm_to_parquet(raw_dir=args.raw_dir, out_dir=args.out_dir)
    profile = profile_curated_parquet(curated_dir=args.out_dir, output_path=args.profile_out)
    print(json.dumps(profile, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
