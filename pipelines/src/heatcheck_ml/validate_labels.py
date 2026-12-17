"""Generate Phase 1 label validation figures and threshold sensitivity report."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from heatcheck_ml.labels import LabelConfig, build_labels_sql

SENSITIVITY_GRID: tuple[tuple[float, float], ...] = (
    (0.80, 0.85),
    (0.85, 0.90),
    (0.90, 0.95),
)


def _plot_onset_seasonality(
    con: duckdb.DuckDBPyConnection, labels_path: Path, out_png: Path
) -> list[tuple[str, int]]:
    rows = con.execute(
        f"""
        SELECT week_start, SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)::BIGINT AS onsets
        FROM read_parquet('{labels_path.as_posix()}')
        GROUP BY week_start
        ORDER BY week_start
        """
    ).fetchall()

    dates = [row[0] for row in rows]
    counts = [int(row[1]) for row in rows]

    fig, ax = plt.subplots(figsize=(12, 4.5), dpi=150)
    ax.bar(dates, counts, width=5.5, color="#111111", edgecolor="none")
    ax.set_title(
        "Market-Adjusted Onsets Over Time (Channel-Controlled PI <= 0.85 / 0.90)",
        fontsize=11,
        fontweight="bold",
        color="#111111",
    )
    ax.set_xlabel("ISO Week Start")
    ax.set_ylabel("Market-Adjusted Family Onsets")
    ax.grid(axis="y", color="#E5E5E5", linestyle="-", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fig.autofmt_xdate(rotation=35)
    fig.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png)
    plt.close(fig)

    return [(str(d), c) for d, c in zip(dates, counts, strict=True)]


def _plot_sample_families(
    con: duckdb.DuckDBPyConnection,
    labels_path: Path,
    out_png: Path,
    sample_families: int = 20,
) -> list[str]:
    fam_rows = con.execute(
        f"""
        WITH fam_stats AS (
            SELECT
                family_id,
                COUNT(*) AS n_weeks,
                SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END) AS n_onsets
            FROM read_parquet('{labels_path.as_posix()}')
            WHERE price_index IS NOT NULL
            GROUP BY family_id
        )
        SELECT family_id
        FROM fam_stats
        ORDER BY (CASE WHEN n_onsets > 0 THEN 0 ELSE 1 END), n_weeks DESC, hash(family_id)
        LIMIT {sample_families}
        """
    ).fetchall()
    family_ids = [str(r[0]) for r in fam_rows]
    if not family_ids:
        return []

    ncols = 4 if len(family_ids) >= 4 else len(family_ids)
    nrows = (len(family_ids) + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(3.8 * ncols, 2.5 * nrows), dpi=140)
    flat_axes = [axes] if nrows * ncols == 1 else list(axes.flat)

    for ax, fam_id in zip(flat_axes, family_ids, strict=False):
        series = con.execute(
            f"""
            SELECT week_start, price_index, is_onset_week
            FROM read_parquet('{labels_path.as_posix()}')
            WHERE family_id = '{fam_id}' AND price_index IS NOT NULL
            ORDER BY week_start
            """
        ).fetchall()
        xs = [r[0] for r in series]
        ys = [float(r[1]) for r in series]
        onset_xs = [r[0] for r in series if r[2]]
        onset_ys = [float(r[1]) for r in series if r[2]]

        ax.plot(xs, ys, color="#111111", linewidth=1.2)
        ax.axhline(0.85, color="#757575", linestyle="--", linewidth=0.8)
        if onset_xs:
            ax.scatter(onset_xs, onset_ys, color="#FE0000", s=26, zorder=5, label="Onset")
        ax.set_title(f"Family {fam_id}", fontsize=8.5, fontweight="bold")
        ax.set_ylim(0.35, 1.25)
        ax.tick_params(axis="x", labelsize=6, labelrotation=35)
        ax.tick_params(axis="y", labelsize=7)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    for ax in flat_axes[len(family_ids) :]:
        ax.axis("off")

    fig.suptitle(
        f"Sampled Families ({len(family_ids)}): Market-Adjusted Price Index & Detected Onsets",
        fontsize=12,
        fontweight="bold",
        y=0.995,
    )
    fig.tight_layout(rect=(0.0, 0.0, 1.0, 0.97))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png)
    plt.close(fig)
    return family_ids


def _compute_sensitivity(
    con: duckdb.DuckDBPyConnection,
    curated_dir: Path,
    min_weekly_units: int = 5,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for drop_thr, persist_thr in SENSITIVITY_GRID:
        cfg = LabelConfig(
            pi_drop_threshold=drop_thr,
            pi_persist_threshold=persist_thr,
            min_weekly_units=min_weekly_units,
        )
        sql = build_labels_sql(curated_dir=curated_dir, config=cfg)
        con.execute(f"CREATE OR REPLACE TEMP VIEW _sens_lbl AS {sql}")
        row = con.execute(
            """
            SELECT
                COUNT(*)::BIGINT AS total_family_weeks,
                SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)::BIGINT AS total_onsets,
                SUM(CASE WHEN is_eligible AND y_4w IS NOT NULL THEN 1 ELSE 0 END)::BIGINT
                    AS eligible_rows_4w,
                AVG(CASE WHEN is_eligible AND y_2w IS NOT NULL THEN y_2w::DOUBLE END)
                    AS pos_rate_2w,
                AVG(CASE WHEN is_eligible AND y_4w IS NOT NULL THEN y_4w::DOUBLE END)
                    AS pos_rate_4w,
                AVG(CASE WHEN is_eligible AND y_6w IS NOT NULL THEN y_6w::DOUBLE END)
                    AS pos_rate_6w
            FROM _sens_lbl
            """
        ).fetchone()
        assert row is not None

        peak_rows = con.execute(
            """
            SELECT week_start, SUM(CASE WHEN is_onset_week THEN 1 ELSE 0 END)::BIGINT AS onsets
            FROM _sens_lbl
            GROUP BY week_start
            ORDER BY onsets DESC, week_start ASC
            LIMIT 5
            """
        ).fetchall()
        top_5_peaks = [(str(r[0]), int(r[1])) for r in peak_rows]

        results.append(
            {
                "pi_drop_threshold": drop_thr,
                "pi_persist_threshold": persist_thr,
                "total_family_weeks": int(row[0]),
                "total_onsets": int(row[1]),
                "eligible_rows_4w": int(row[2]),
                "pos_rate_2w": float(row[3]) if row[3] is not None else 0.0,
                "pos_rate_4w": float(row[4]) if row[4] is not None else 0.0,
                "pos_rate_6w": float(row[5]) if row[5] is not None else 0.0,
                "top_5_peaks": top_5_peaks,
            }
        )
    return results


def generate_label_validation_report(
    curated_dir: Path,
    labels_path: Path,
    figures_dir: Path,
    report_path: Path,
    sample_families: int = 20,
) -> dict[str, Any]:
    """Generate seasonality plot, 20-family sample plot, and threshold sensitivity markdown."""
    con = duckdb.connect()
    try:
        seasonality_png = figures_dir / "onset_seasonality.png"
        sample_png = figures_dir / "sample_20_families.png"

        weekly_onsets = _plot_onset_seasonality(con, labels_path, seasonality_png)
        sampled_ids = _plot_sample_families(con, labels_path, sample_png, sample_families)
        sensitivity = _compute_sensitivity(con, curated_dir)
    finally:
        con.close()

    top_weeks = sorted(weekly_onsets, key=lambda x: x[1], reverse=True)[:5]

    lines = [
        "# Phase 1 — Label Validation Report (Market-Adjusted Onsets)",
        "",
        "Generated directly from `data/curated/` via `heatcheck_ml.validate_labels` "
        "(see [label-spec.md](label-spec.md) and ADR-0008; primary thresholds `0.85 / 0.90`, "
        "minimum history `>= 8` weeks).",
        "",
        "## 1. Threshold Sensitivity (0.80 / 0.85 / 0.90)",
        "",
        "| Thresholds (`PI_w / PI_{w+1}`) | Total Family-Weeks | Market-Adjusted Onsets | "
        "Eligible Rows (`N=4`) | Pos Rate `N=2` | Pos Rate `N=4` | Pos Rate `N=6` |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in sensitivity:
        lines.append(
            f"| `{s['pi_drop_threshold']:.2f} / {s['pi_persist_threshold']:.2f}` | "
            f"{s['total_family_weeks']:,} | {s['total_onsets']:,} | "
            f"{s['eligible_rows_4w']:,} | "
            f"{s['pos_rate_2w'] * 100:.2f}% | {s['pos_rate_4w'] * 100:.2f}% | "
            f"{s['pos_rate_6w'] * 100:.2f}% |"
        )

    lines.extend(["", "### Top-5 Peak Weeks by Threshold", ""])
    for s in sensitivity:
        label = f"`{s['pi_drop_threshold']:.2f} / {s['pi_persist_threshold']:.2f}`"
        peaks_str = ", ".join(f"`{wk}` ({cnt:,})" for wk, cnt in s["top_5_peaks"])
        lines.append(f"- **{label}:** {peaks_str}")

    lines.extend(
        [
            "",
            "## 2. Market-Adjusted Onsets by Calendar Week",
            "",
            "![Market-adjusted onsets](figures/phase-1/onset_seasonality.png)",
            "",
            f"## 3. Sampled Families ({len(sampled_ids)} Families: Market-Adjusted `PI(f, w)`)",
            "",
            "![Sampled families](figures/phase-1/sample_20_families.png)",
            "",
            "Sampled `product_code` families: "
            + ", ".join(f"`{fid}`" for fid in sampled_ids)
            + ".",
            "",
        ]
    )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "sampled_families": sampled_ids,
        "top_weeks": top_weeks,
        "sensitivity": sensitivity,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Phase 1 label validation figures.")
    parser.add_argument("--curated-dir", type=Path, default=Path("data/curated"))
    parser.add_argument(
        "--labels-path", type=Path, default=Path("data/features/family_week_labels.parquet")
    )
    parser.add_argument("--figures-dir", type=Path, default=Path("docs/figures/phase-1"))
    parser.add_argument("--report-path", type=Path, default=Path("docs/label-validation.md"))
    parser.add_argument("--sample-families", type=int, default=20)
    args = parser.parse_args(argv)

    generate_label_validation_report(
        curated_dir=args.curated_dir,
        labels_path=args.labels_path,
        figures_dir=args.figures_dir,
        report_path=args.report_path,
        sample_families=args.sample_families,
    )
    print(f"Wrote label validation report to {args.report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
