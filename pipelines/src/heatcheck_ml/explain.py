"""Deterministic SHAP TreeExplainer reasons with explicit log-odds units."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import shap

from heatcheck_ml.features import FEATURE_COLUMNS

if TYPE_CHECKING:
    from heatcheck_ml.train import CalibratedLgbmModel

FEATURE_LABELS: dict[str, tuple[str, str]] = {
    "units_w": ("Weekly units sold", "count"),
    "units_4w": ("4-week units sold", "count"),
    "units_8w": ("8-week units sold", "count"),
    "velocity_ratio": ("4-week sales velocity ratio", "ratio"),
    "velocity_decay": ("6-week log-sales slope", "float"),
    "weeks_since_first_sale": ("Family age (weeks)", "count"),
    "weeks_since_peak": ("Weeks since sales peak", "count"),
    "share_of_lifetime_sales_so_far": ("Share of lifetime sales in last 4w", "pct"),
    "new_buyer_ratio": ("New-buyer share", "pct"),
    "repeat_buyer_ratio": ("Repeat-buyer share", "pct"),
    "new_buyer_ratio_change_4w": ("4-week change in new-buyer share", "signed_pct"),
    "active_variants": ("Active variants (4w)", "count"),
    "variant_growth_4w": ("4-week variant growth", "signed_pct"),
    "top_variant_share": ("Variant concentration (HHI)", "float"),
    "variant_new_count": ("New variants launched (4w)", "count"),
    "price_dispersion_4w": ("4-week price dispersion (CV)", "float"),
    "pi_w": ("Market-adjusted price index", "ratio"),
    "pi_lag_1": ("Price index (1w lag)", "ratio"),
    "pi_lag_2": ("Price index (2w lag)", "ratio"),
    "pi_lag_4": ("Price index (4w lag)", "ratio"),
    "min_pi_4w": ("4-week minimum price index", "ratio"),
    "peer_markdown_rate": ("Peer category markdown rate", "pct"),
    "online_share": ("Online sales share", "pct"),
    "online_share_change_4w": ("4-week change in online share", "signed_pct"),
    "avg_customer_age": ("Average buyer age", "float"),
    "buyer_count_4w": ("Distinct buyers (4w)", "count"),
    "week_of_year_sin": ("Calendar seasonality (sin)", "float"),
    "week_of_year_cos": ("Calendar seasonality (cos)", "float"),
    "weeks_to_season_end": ("Weeks to season end", "count"),
}


@dataclass(frozen=True)
class ShapReason:
    """Single SHAP feature attribution in explicit log-odds units."""

    feature: str
    value: float | None
    contribution: float
    unit: str
    direction: str
    text: str


def _format_value(val: float | None, kind: str) -> str:
    if val is None or math.isnan(val):
        return "missing"
    if kind == "count":
        return f"{val:.0f}"
    if kind == "ratio":
        return f"{val:.2f}x"
    if kind == "pct":
        return f"{val * 100:.0f}%"
    if kind == "signed_pct":
        return f"{val * 100:+.0f}%"
    return f"{val:.2f}"


def format_reason_text(feature: str, value: float | None, shap_log_odds: float) -> str:
    """Format a deterministic human-readable reason string with explicit log-odds units."""
    label, kind = FEATURE_LABELS.get(feature, (feature, "float"))
    val_str = _format_value(value, kind)
    return f"{label}: {val_str} ({shap_log_odds:+.2f} log-odds)"


def explain_predictions(
    model: CalibratedLgbmModel,
    df: pd.DataFrame,
    top_k: int = 5,
) -> list[list[ShapReason]]:
    """Compute top-K SHAP TreeExplainer reasons per row in explicit log-odds units."""
    feature_names = list(FEATURE_COLUMNS)
    x = df[feature_names].to_numpy(dtype=float)

    explainer = shap.TreeExplainer(model.classifier)
    raw_shap = explainer.shap_values(x)
    # LightGBM binary TreeExplainer may return either (n, f) or [neg_class, pos_class]
    shap_matrix = np.asarray(raw_shap[1] if isinstance(raw_shap, list) else raw_shap, dtype=float)

    results: list[list[ShapReason]] = []
    for row_idx in range(len(df)):
        row_shap = shap_matrix[row_idx]
        order = np.argsort(-np.abs(row_shap))[:top_k]
        row_reasons: list[ShapReason] = []
        for feat_idx in order:
            feat = feature_names[int(feat_idx)]
            raw_val = x[row_idx, int(feat_idx)]
            val = None if np.isnan(raw_val) else float(raw_val)
            contrib = float(row_shap[int(feat_idx)])
            direction = "increases_risk" if contrib >= 0.0 else "decreases_risk"
            row_reasons.append(
                ShapReason(
                    feature=feat,
                    value=val,
                    contribution=contrib,
                    unit="log-odds",
                    direction=direction,
                    text=format_reason_text(feat, val, contrib),
                )
            )
        results.append(row_reasons)
    return results
