"""Compute channel-controlled, market-adjusted weekly price index and markdown-onset labels."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import duckdb


@dataclass(frozen=True)
class LabelConfig:
    """Thresholds and eligibility parameters for market-adjusted onset labeling (ADR-0008)."""

    pi_drop_threshold: float = 0.85
    pi_persist_threshold: float = 0.90
    ref_window_weeks: int = 8
    onset_cooldown_weeks: int = 4
    min_history_weeks: int = 8
    min_weekly_units: int = 5


def build_labels_sql(
    curated_dir: Path,
    config: LabelConfig,
    max_t_dat: str | None = None,
) -> str:
    """Build DuckDB SQL returning the weekly family_week_labels relation."""
    tx_glob = f"{(curated_dir / 'transactions').as_posix()}/**/*.parquet"
    articles_file = (curated_dir / "articles.parquet").as_posix()

    ref_days = config.ref_window_weeks * 7
    cooldown_days = config.onset_cooldown_weeks * 7
    t_dat_filter = f"WHERE t.t_dat <= DATE '{max_t_dat}'" if max_t_dat else ""

    return f"""
    WITH raw_tx AS (
        SELECT
            CAST(date_trunc('week', t.t_dat) AS DATE) AS week_start,
            a.product_code AS family_id,
            t.article_id,
            t.sales_channel_id,
            t.price
        FROM read_parquet('{tx_glob}', hive_partitioning=true) AS t
        INNER JOIN read_parquet('{articles_file}') AS a
            ON t.article_id = a.article_id
        {t_dat_filter}
    ),
    article_channel_week AS (
        SELECT
            family_id,
            article_id,
            sales_channel_id,
            week_start,
            COUNT(*)::BIGINT AS cell_units,
            MEDIAN(price) AS weekly_median_price
        FROM raw_tx
        GROUP BY family_id, article_id, sales_channel_id, week_start
    ),
    article_channel_pi AS (
        SELECT
            family_id,
            article_id,
            sales_channel_id,
            week_start,
            cell_units,
            weekly_median_price,
            MEDIAN(weekly_median_price) OVER (
                PARTITION BY article_id, sales_channel_id
                ORDER BY week_start
                RANGE BETWEEN INTERVAL {ref_days} DAYS PRECEDING
                          AND INTERVAL 7 DAYS PRECEDING
            ) AS ref_price
        FROM article_channel_week
    ),
    family_week_raw_pi AS (
        SELECT
            family_id,
            week_start,
            SUM(cell_units)::BIGINT AS units_w,
            CASE
                WHEN SUM(cell_units) >= {config.min_weekly_units}
                 AND SUM(CASE WHEN ref_price > 0 THEN cell_units ELSE 0 END) > 0
                THEN SUM(
                    CASE WHEN ref_price > 0
                         THEN (weekly_median_price / ref_price) * cell_units
                         ELSE 0.0
                    END
                ) / SUM(CASE WHEN ref_price > 0 THEN cell_units ELSE 0 END)
                ELSE NULL
            END AS raw_price_index
        FROM article_channel_pi
        GROUP BY family_id, week_start
    ),
    market_weekly_pi AS (
        SELECT
            week_start,
            CASE
                WHEN SUM(CASE WHEN raw_price_index IS NOT NULL THEN units_w ELSE 0 END) > 0
                THEN SUM(
                    CASE WHEN raw_price_index IS NOT NULL
                         THEN raw_price_index * units_w
                         ELSE 0.0
                    END
                ) / SUM(CASE WHEN raw_price_index IS NOT NULL THEN units_w ELSE 0 END)
                ELSE NULL
            END AS market_price_index
        FROM family_week_raw_pi
        GROUP BY week_start
    ),
    family_week_base AS (
        SELECT
            f.family_id,
            f.week_start,
            f.units_w,
            f.raw_price_index,
            m.market_price_index,
            CASE
                WHEN f.raw_price_index IS NOT NULL AND m.market_price_index > 0
                THEN f.raw_price_index / m.market_price_index
                ELSE NULL
            END AS price_index
        FROM family_week_raw_pi AS f
        INNER JOIN market_weekly_pi AS m
            ON f.week_start = m.week_start
    ),
    family_bounds AS (
        SELECT
            family_id,
            MIN(week_start) AS first_sale_week
        FROM family_week_base
        GROUP BY family_id
    ),
    global_bounds AS (
        SELECT MAX(week_start) AS max_week
        FROM family_week_base
    ),
    family_with_neighbors AS (
        SELECT
            cur.family_id,
            cur.week_start,
            cur.units_w,
            cur.raw_price_index,
            cur.market_price_index,
            cur.price_index,
            nxt.price_index AS next_week_price_index,
            prv.price_index AS prev_week_price_index,
            (date_diff('day', fb.first_sale_week, cur.week_start) / 7)::INTEGER
                AS weeks_since_first_sale,
            gb.max_week
        FROM family_week_base AS cur
        INNER JOIN family_bounds AS fb
            ON cur.family_id = fb.family_id
        CROSS JOIN global_bounds AS gb
        LEFT JOIN family_week_base AS nxt
            ON cur.family_id = nxt.family_id
           AND nxt.week_start = cur.week_start + INTERVAL 7 DAYS
        LEFT JOIN family_week_base AS prv
            ON cur.family_id = prv.family_id
           AND prv.week_start = cur.week_start - INTERVAL 7 DAYS
    ),
    markdown_flags AS (
        SELECT
            family_id,
            week_start,
            units_w,
            raw_price_index,
            market_price_index,
            price_index,
            weeks_since_first_sale,
            max_week,
            COALESCE(
                weeks_since_first_sale >= {config.min_history_weeks}
                AND price_index <= {config.pi_drop_threshold}
                AND next_week_price_index <= {config.pi_persist_threshold},
                FALSE
            ) AS is_markdown_week,
            COALESCE(
                weeks_since_first_sale >= {config.min_history_weeks}
                AND prev_week_price_index <= {config.pi_drop_threshold}
                AND price_index <= {config.pi_persist_threshold},
                FALSE
            ) AS is_markdown_confirmed_as_of_t
        FROM family_with_neighbors
    ),
    onset_flags AS (
        SELECT
            family_id,
            week_start,
            units_w,
            raw_price_index,
            market_price_index,
            price_index,
            weeks_since_first_sale,
            max_week,
            is_markdown_week,
            is_markdown_confirmed_as_of_t,
            (
                is_markdown_week
                AND COALESCE(
                    MAX(CASE WHEN is_markdown_week THEN 1 ELSE 0 END) OVER (
                        PARTITION BY family_id
                        ORDER BY week_start
                        RANGE BETWEEN INTERVAL {cooldown_days} DAYS PRECEDING
                                  AND INTERVAL 7 DAYS PRECEDING
                    ),
                    0
                ) = 0
            ) AS is_onset_week
        FROM markdown_flags
    )
    SELECT
        family_id,
        week_start,
        units_w,
        raw_price_index,
        market_price_index,
        price_index,
        weeks_since_first_sale,
        is_markdown_week,
        is_markdown_confirmed_as_of_t,
        is_onset_week,
        (
            weeks_since_first_sale >= {config.min_history_weeks}
            AND units_w >= {config.min_weekly_units}
            AND price_index IS NOT NULL
            AND NOT is_markdown_week
            AND NOT is_markdown_confirmed_as_of_t
        ) AS is_eligible,
        CASE
            WHEN week_start > max_week - INTERVAL 14 DAYS THEN NULL
            ELSE COALESCE(
                MAX(CASE WHEN is_onset_week THEN 1 ELSE 0 END) OVER (
                    PARTITION BY family_id
                    ORDER BY week_start
                    RANGE BETWEEN INTERVAL 7 DAYS FOLLOWING
                              AND INTERVAL 14 DAYS FOLLOWING
                ),
                0
            )::INTEGER
        END AS y_2w,
        CASE
            WHEN week_start > max_week - INTERVAL 28 DAYS THEN NULL
            ELSE COALESCE(
                MAX(CASE WHEN is_onset_week THEN 1 ELSE 0 END) OVER (
                    PARTITION BY family_id
                    ORDER BY week_start
                    RANGE BETWEEN INTERVAL 7 DAYS FOLLOWING
                              AND INTERVAL 28 DAYS FOLLOWING
                ),
                0
            )::INTEGER
        END AS y_4w,
        CASE
            WHEN week_start > max_week - INTERVAL 42 DAYS THEN NULL
            ELSE COALESCE(
                MAX(CASE WHEN is_onset_week THEN 1 ELSE 0 END) OVER (
                    PARTITION BY family_id
                    ORDER BY week_start
                    RANGE BETWEEN INTERVAL 7 DAYS FOLLOWING
                              AND INTERVAL 42 DAYS FOLLOWING
                ),
                0
            )::INTEGER
        END AS y_6w
    FROM onset_flags
    ORDER BY family_id, week_start
    """


def build_family_week_labels(
    curated_dir: Path,
    out_path: Path,
    config: LabelConfig | None = None,
) -> Path:
    """Materialize ``family_week_labels.parquet`` from curated H&M Parquet files."""
    cfg = config or LabelConfig()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sql = build_labels_sql(curated_dir=curated_dir, config=cfg)

    con = duckdb.connect()
    try:
        con.execute(f"COPY ({sql}) TO '{out_path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build weekly market-adjusted onset labels.")
    parser.add_argument("--curated-dir", type=Path, default=Path("data/curated"))
    parser.add_argument(
        "--out-path", type=Path, default=Path("data/features/family_week_labels.parquet")
    )
    parser.add_argument("--pi-drop", type=float, default=0.85)
    parser.add_argument("--pi-persist", type=float, default=0.90)
    parser.add_argument("--min-weekly-units", type=int, default=5)
    args = parser.parse_args(argv)

    cfg = LabelConfig(
        pi_drop_threshold=args.pi_drop,
        pi_persist_threshold=args.pi_persist,
        min_weekly_units=args.min_weekly_units,
    )
    build_family_week_labels(curated_dir=args.curated_dir, out_path=args.out_path, config=cfg)
    print(f"Wrote labels to {args.out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
