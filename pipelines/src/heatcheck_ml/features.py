"""Compute strictly point-in-time weekly features for product families via DuckDB."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from heatcheck_ml.labels import LabelConfig

FEATURE_COLUMNS: tuple[str, ...] = (
    # Saturation & demand
    "units_w",
    "units_4w",
    "units_8w",
    "velocity_ratio",
    "velocity_decay",
    "weeks_since_first_sale",
    "weeks_since_peak",
    "share_of_lifetime_sales_so_far",
    "new_buyer_ratio",
    "repeat_buyer_ratio",
    "new_buyer_ratio_change_4w",
    "active_variants",
    "variant_growth_4w",
    "top_variant_share",
    "variant_new_count",
    # Price
    "price_dispersion_4w",
    "pi_w",
    "pi_lag_1",
    "pi_lag_2",
    "pi_lag_4",
    "min_pi_4w",
    "peer_markdown_rate",
    # Channel & customer
    "online_share",
    "online_share_change_4w",
    "avg_customer_age",
    "buyer_count_4w",
    # Calendar
    "week_of_year_sin",
    "week_of_year_cos",
    "weeks_to_season_end",
)


def build_features_sql(
    curated_dir: Path,
    config: LabelConfig | None = None,
    max_t_dat: str | None = None,
) -> str:
    """Build DuckDB SQL returning strictly point-in-time features per (family_id, week_start)."""
    cfg = config or LabelConfig()
    tx_glob = f"{(curated_dir / 'transactions').as_posix()}/**/*.parquet"
    articles_file = (curated_dir / "articles.parquet").as_posix()
    customers_file = (curated_dir / "customers.parquet").as_posix()

    ref_days = cfg.ref_window_weeks * 7
    t_dat_filter = f"WHERE t.t_dat <= DATE '{max_t_dat}'" if max_t_dat else ""

    return f"""
    WITH raw_tx AS (
        SELECT
            CAST(date_trunc('week', t.t_dat) AS DATE) AS week_start,
            a.product_code AS family_id,
            a.product_type_name,
            t.article_id,
            t.customer_id,
            t.price,
            t.sales_channel_id,
            c.age AS customer_age
        FROM read_parquet('{tx_glob}', hive_partitioning=true) AS t
        INNER JOIN read_parquet('{articles_file}') AS a
            ON t.article_id = a.article_id
        LEFT JOIN read_parquet('{customers_file}') AS c
            ON t.customer_id = c.customer_id
        {t_dat_filter}
    ),
    article_channel_week AS (
        SELECT
            family_id,
            ANY_VALUE(product_type_name) AS product_type_name,
            article_id,
            sales_channel_id,
            week_start,
            COUNT(*)::BIGINT AS cell_units,
            MEDIAN(price) AS weekly_median_price
        FROM raw_tx
        GROUP BY family_id, article_id, sales_channel_id, week_start
    ),
    article_week AS (
        SELECT
            family_id,
            ANY_VALUE(product_type_name) AS product_type_name,
            article_id,
            week_start,
            COUNT(*)::BIGINT AS article_units,
            MEDIAN(price) AS weekly_median_price
        FROM raw_tx
        GROUP BY family_id, article_id, week_start
    ),
    article_first_week AS (
        SELECT
            article_id,
            MIN(week_start) AS article_first_sale_week
        FROM article_week
        GROUP BY article_id
    ),
    article_channel_pi AS (
        SELECT
            family_id,
            product_type_name,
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
    article_pi AS (
        SELECT
            aw.family_id,
            aw.product_type_name,
            aw.article_id,
            aw.week_start,
            aw.article_units,
            aw.weekly_median_price,
            afw.article_first_sale_week
        FROM article_week AS aw
        INNER JOIN article_first_week AS afw
            ON aw.article_id = afw.article_id
    ),
    family_week_raw_price AS (
        SELECT
            family_id,
            ANY_VALUE(product_type_name) AS product_type_name,
            week_start,
            SUM(cell_units)::BIGINT AS units_w,
            CASE
                WHEN SUM(cell_units) >= {cfg.min_weekly_units}
                 AND SUM(CASE WHEN ref_price > 0 THEN cell_units ELSE 0 END) > 0
                THEN SUM(
                    CASE WHEN ref_price > 0
                         THEN (weekly_median_price / ref_price) * cell_units
                         ELSE 0.0
                    END
                ) / SUM(CASE WHEN ref_price > 0 THEN cell_units ELSE 0 END)
                ELSE NULL
            END AS raw_pi_w
        FROM article_channel_pi
        GROUP BY family_id, week_start
    ),
    market_week_price AS (
        SELECT
            week_start,
            CASE
                WHEN SUM(CASE WHEN raw_pi_w IS NOT NULL THEN units_w ELSE 0 END) > 0
                THEN SUM(
                    CASE WHEN raw_pi_w IS NOT NULL THEN raw_pi_w * units_w ELSE 0.0 END
                ) / SUM(CASE WHEN raw_pi_w IS NOT NULL THEN units_w ELSE 0 END)
                ELSE NULL
            END AS market_pi_w
        FROM family_week_raw_price
        GROUP BY week_start
    ),
    family_week_price AS (
        SELECT
            f.family_id,
            f.product_type_name,
            f.week_start,
            f.units_w,
            CASE
                WHEN f.raw_pi_w IS NOT NULL AND m.market_pi_w > 0
                THEN f.raw_pi_w / m.market_pi_w
                ELSE NULL
            END AS pi_w
        FROM family_week_raw_price AS f
        INNER JOIN market_week_price AS m
            ON f.week_start = m.week_start
    ),
    family_week_channel_age AS (
        SELECT
            family_id,
            week_start,
            SUM(CASE WHEN sales_channel_id = 2 THEN 1 ELSE 0 END)::DOUBLE
                / COUNT(*)::DOUBLE AS online_share,
            SUM(CASE WHEN customer_age IS NOT NULL THEN customer_age ELSE 0.0 END)::DOUBLE
                AS age_sum_w,
            COUNT(customer_age)::BIGINT AS age_cnt_w
        FROM raw_tx
        GROUP BY family_id, week_start
    ),
    family_buyer_week AS (
        SELECT
            family_id,
            customer_id,
            week_start
        FROM raw_tx
        GROUP BY family_id, customer_id, week_start
    ),
    family_buyer_first AS (
        SELECT
            family_id,
            customer_id,
            MIN(week_start) AS first_buy_week
        FROM family_buyer_week
        GROUP BY family_id, customer_id
    ),
    family_week_buyers AS (
        SELECT
            fbw.family_id,
            fbw.week_start,
            AVG(CASE WHEN fbf.first_buy_week = fbw.week_start THEN 1.0 ELSE 0.0 END)
                AS new_buyer_ratio
        FROM family_buyer_week AS fbw
        INNER JOIN family_buyer_first AS fbf
            ON fbw.family_id = fbf.family_id
           AND fbw.customer_id = fbf.customer_id
        GROUP BY fbw.family_id, fbw.week_start
    ),
    buyer_count_4w_cte AS (
        SELECT
            fwp.family_id,
            fwp.week_start,
            COUNT(DISTINCT fbw.customer_id)::BIGINT AS buyer_count_4w
        FROM family_week_price AS fwp
        INNER JOIN family_buyer_week AS fbw
            ON fwp.family_id = fbw.family_id
           AND fbw.week_start BETWEEN fwp.week_start - INTERVAL 21 DAYS AND fwp.week_start
        GROUP BY fwp.family_id, fwp.week_start
    ),
    variant_4w_per_article AS (
        SELECT
            fwp.family_id,
            fwp.week_start,
            ap.article_id,
            SUM(ap.article_units)::DOUBLE AS art_units_4w,
            AVG(ap.weekly_median_price) AS art_price_4w,
            BOOL_OR(
                ap.article_first_sale_week
                BETWEEN fwp.week_start - INTERVAL 21 DAYS AND fwp.week_start
            ) AS is_new_variant_4w
        FROM family_week_price AS fwp
        INNER JOIN article_pi AS ap
            ON fwp.family_id = ap.family_id
           AND ap.week_start BETWEEN fwp.week_start - INTERVAL 21 DAYS AND fwp.week_start
        GROUP BY fwp.family_id, fwp.week_start, ap.article_id
    ),
    variant_4w_agg AS (
        SELECT
            family_id,
            week_start,
            COUNT(*)::BIGINT AS active_variants,
            SUM(CASE WHEN is_new_variant_4w THEN 1 ELSE 0 END)::BIGINT AS variant_new_count,
            SUM(POWER(art_units_4w / NULLIF(total_units_4w, 0.0), 2)) AS top_variant_share,
            CASE
                WHEN COUNT(*) >= 2 AND AVG(art_price_4w) > 0
                THEN STDDEV_POP(art_price_4w) / AVG(art_price_4w)
                ELSE 0.0
            END AS price_dispersion_4w
        FROM (
            SELECT
                family_id,
                week_start,
                article_id,
                art_units_4w,
                art_price_4w,
                is_new_variant_4w,
                SUM(art_units_4w) OVER (PARTITION BY family_id, week_start) AS total_units_4w
            FROM variant_4w_per_article
        )
        GROUP BY family_id, week_start
    ),
    velocity_decay_cte AS (
        SELECT
            cur.family_id,
            cur.week_start,
            REGR_SLOPE(
                LN(hist.units_w + 1.0),
                date_diff('day', DATE '2018-01-01', hist.week_start) / 7.0
            ) AS velocity_decay
        FROM family_week_price AS cur
        INNER JOIN family_week_price AS hist
            ON cur.family_id = hist.family_id
           AND hist.week_start BETWEEN cur.week_start - INTERVAL 35 DAYS AND cur.week_start
        GROUP BY cur.family_id, cur.week_start
    ),
    family_base AS (
        SELECT
            fwp.family_id,
            fwp.product_type_name,
            fwp.week_start,
            fwp.units_w,
            fwp.pi_w,
            ca.online_share,
            ca.age_sum_w,
            ca.age_cnt_w,
            fwb.new_buyer_ratio,
            1.0 - fwb.new_buyer_ratio AS repeat_buyer_ratio,
            bc4.buyer_count_4w,
            v4.active_variants,
            v4.variant_new_count,
            v4.top_variant_share,
            v4.price_dispersion_4w,
            vd.velocity_decay,
            prv1.pi_w AS pi_lag_1,
            prv2.pi_w AS pi_lag_2,
            prv4.pi_w AS pi_lag_4,
            prv4_b.new_buyer_ratio AS new_buyer_ratio_lag_4,
            prv4_v.active_variants AS active_variants_lag_4,
            prv4_c.online_share AS online_share_lag_4,
            COALESCE(
                prv1.pi_w <= {cfg.pi_drop_threshold}
                AND fwp.pi_w <= {cfg.pi_persist_threshold},
                FALSE
            ) AS is_md_confirmed_t
        FROM family_week_price AS fwp
        INNER JOIN family_week_channel_age AS ca
            ON fwp.family_id = ca.family_id AND fwp.week_start = ca.week_start
        INNER JOIN family_week_buyers AS fwb
            ON fwp.family_id = fwb.family_id AND fwp.week_start = fwb.week_start
        INNER JOIN buyer_count_4w_cte AS bc4
            ON fwp.family_id = bc4.family_id AND fwp.week_start = bc4.week_start
        INNER JOIN variant_4w_agg AS v4
            ON fwp.family_id = v4.family_id AND fwp.week_start = v4.week_start
        LEFT JOIN velocity_decay_cte AS vd
            ON fwp.family_id = vd.family_id AND fwp.week_start = vd.week_start
        LEFT JOIN family_week_price AS prv1
            ON fwp.family_id = prv1.family_id
           AND prv1.week_start = fwp.week_start - INTERVAL 7 DAYS
        LEFT JOIN family_week_price AS prv2
            ON fwp.family_id = prv2.family_id
           AND prv2.week_start = fwp.week_start - INTERVAL 14 DAYS
        LEFT JOIN family_week_price AS prv4
            ON fwp.family_id = prv4.family_id
           AND prv4.week_start = fwp.week_start - INTERVAL 28 DAYS
        LEFT JOIN family_week_buyers AS prv4_b
            ON fwp.family_id = prv4_b.family_id
           AND prv4_b.week_start = fwp.week_start - INTERVAL 28 DAYS
        LEFT JOIN variant_4w_agg AS prv4_v
            ON fwp.family_id = prv4_v.family_id
           AND prv4_v.week_start = fwp.week_start - INTERVAL 28 DAYS
        LEFT JOIN family_week_channel_age AS prv4_c
            ON fwp.family_id = prv4_c.family_id
           AND prv4_c.week_start = fwp.week_start - INTERVAL 28 DAYS
    ),
    peer_md_totals AS (
        SELECT
            product_type_name,
            week_start,
            COUNT(*)::BIGINT AS peer_total_count,
            SUM(CASE WHEN is_md_confirmed_t THEN 1 ELSE 0 END)::BIGINT AS peer_md_count
        FROM family_base
        GROUP BY product_type_name, week_start
    ),
    family_windows AS (
        SELECT
            fb.*,
            SUM(fb.units_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                RANGE BETWEEN INTERVAL 21 DAYS PRECEDING AND CURRENT ROW
            )::BIGINT AS units_4w,
            SUM(fb.units_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                RANGE BETWEEN INTERVAL 49 DAYS PRECEDING AND CURRENT ROW
            )::BIGINT AS units_8w,
            SUM(fb.units_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            )::BIGINT AS cum_units_so_far,
            MIN(fb.week_start) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS first_sale_week,
            MAX(fb.units_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS running_max_units,
            MIN(fb.pi_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                RANGE BETWEEN INTERVAL 21 DAYS PRECEDING AND CURRENT ROW
            ) AS min_pi_4w,
            SUM(fb.age_sum_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                RANGE BETWEEN INTERVAL 21 DAYS PRECEDING AND CURRENT ROW
            ) AS age_sum_4w,
            SUM(fb.age_cnt_w) OVER (
                PARTITION BY fb.family_id
                ORDER BY fb.week_start
                RANGE BETWEEN INTERVAL 21 DAYS PRECEDING AND CURRENT ROW
            ) AS age_cnt_4w,
            pmt.peer_total_count,
            pmt.peer_md_count
        FROM family_base AS fb
        INNER JOIN peer_md_totals AS pmt
            ON fb.product_type_name = pmt.product_type_name
           AND fb.week_start = pmt.week_start
    ),
    family_with_peak AS (
        SELECT
            fw.*,
            MAX(CASE WHEN fw.units_w = fw.running_max_units THEN fw.week_start END) OVER (
                PARTITION BY fw.family_id
                ORDER BY fw.week_start
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS peak_week_so_far
        FROM family_windows AS fw
    )
    SELECT
        family_id,
        product_type_name,
        week_start,
        units_w,
        units_4w,
        units_8w,
        CASE
            WHEN (units_8w - units_4w) > 0
            THEN units_4w::DOUBLE / (units_8w - units_4w)::DOUBLE
            ELSE NULL
        END AS velocity_ratio,
        velocity_decay,
        (date_diff('day', first_sale_week, week_start) / 7)::INTEGER AS weeks_since_first_sale,
        (date_diff('day', peak_week_so_far, week_start) / 7)::INTEGER AS weeks_since_peak,
        units_4w::DOUBLE / NULLIF(cum_units_so_far::DOUBLE, 0.0)
            AS share_of_lifetime_sales_so_far,
        new_buyer_ratio,
        repeat_buyer_ratio,
        new_buyer_ratio - new_buyer_ratio_lag_4 AS new_buyer_ratio_change_4w,
        active_variants,
        CASE
            WHEN active_variants_lag_4 > 0
            THEN (active_variants - active_variants_lag_4)::DOUBLE / active_variants_lag_4::DOUBLE
            ELSE NULL
        END AS variant_growth_4w,
        top_variant_share,
        variant_new_count,
        price_dispersion_4w,
        pi_w,
        pi_lag_1,
        pi_lag_2,
        pi_lag_4,
        min_pi_4w,
        CASE
            WHEN peer_total_count > 1
            THEN (peer_md_count - CASE WHEN is_md_confirmed_t THEN 1 ELSE 0 END)::DOUBLE
                 / (peer_total_count - 1)::DOUBLE
            ELSE 0.0
        END AS peer_markdown_rate,
        online_share,
        online_share - online_share_lag_4 AS online_share_change_4w,
        CASE
            WHEN age_cnt_4w > 0 THEN age_sum_4w / age_cnt_4w::DOUBLE
            ELSE NULL
        END AS avg_customer_age,
        buyer_count_4w,
        SIN(2.0 * PI() * EXTRACT(week FROM week_start)::DOUBLE / 52.0) AS week_of_year_sin,
        COS(2.0 * PI() * EXTRACT(week FROM week_start)::DOUBLE / 52.0) AS week_of_year_cos,
        CASE
            WHEN EXTRACT(week FROM week_start) <= 26
            THEN (26 - EXTRACT(week FROM week_start))::INTEGER
            ELSE GREATEST(52 - EXTRACT(week FROM week_start), 0)::INTEGER
        END AS weeks_to_season_end
    FROM family_with_peak
    ORDER BY family_id, week_start
    """


def build_family_week_features(
    curated_dir: Path,
    out_path: Path,
    config: LabelConfig | None = None,
    max_t_dat: str | None = None,
) -> Path:
    """Materialize ``family_week_features.parquet`` from curated H&M Parquet files."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sql = build_features_sql(curated_dir=curated_dir, config=config, max_t_dat=max_t_dat)

    con = duckdb.connect()
    try:
        con.execute(f"COPY ({sql}) TO '{out_path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build strictly point-in-time weekly features.")
    parser.add_argument("--curated-dir", type=Path, default=Path("data/curated"))
    parser.add_argument(
        "--out-path", type=Path, default=Path("data/features/family_week_features.parquet")
    )
    args = parser.parse_args(argv)

    build_family_week_features(curated_dir=args.curated_dir, out_path=args.out_path)
    print(f"Wrote features to {args.out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
